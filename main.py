import os
from datetime import datetime

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import create_engine, text

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql+psycopg://postgres:postgres@localhost:5432/bincom_election")
STATE_ID = 25  # Delta

engine = create_engine(DATABASE_URL, pool_pre_ping=True)
app = FastAPI(title="Delta State Results")
app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")


def query(sql, **params):
    with engine.connect() as conn:
        return conn.execute(text(sql), params).mappings().all()


def get_lgas():
    return query("SELECT lga_id, lga_name FROM lga WHERE state_id = :s ORDER BY lga_name", s=STATE_ID)


def get_parties():
    # party_abbreviation is CHAR(4), so LABOUR is stored as LABO
    return [row["partyid"][:4] for row in query("SELECT partyid FROM party ORDER BY id")]


def render(request, name, **context):
    return templates.TemplateResponse(request=request, name=name, context=context)


@app.get("/")
def home():
    return RedirectResponse("/polling-unit")


@app.get("/api/lgas/{lga_id}")
def lga_options(lga_id: int):
    wards = query("SELECT uniqueid, ward_id, ward_name FROM ward WHERE lga_id = :l ORDER BY ward_name", l=lga_id)
    units = query(
        """SELECT p.uniqueid, p.ward_id, p.uniquewardid, p.polling_unit_number, p.polling_unit_name,
                  EXISTS (SELECT 1 FROM announced_pu_results r
                          WHERE r.polling_unit_uniqueid = CAST(p.uniqueid AS TEXT)) AS has_results
           FROM polling_unit p WHERE p.lga_id = :l
           ORDER BY has_results DESC, p.polling_unit_name""",
        l=lga_id,
    )
    return {"wards": [dict(w) for w in wards], "units": [dict(u) for u in units]}


@app.get("/polling-unit")
def polling_unit(request: Request, unit: int | None = None, saved: bool = False):
    info, results = None, []
    if unit is not None:
        found = query(
            """SELECT p.polling_unit_name, p.polling_unit_number, l.lga_name
               FROM polling_unit p LEFT JOIN lga l ON l.lga_id = p.lga_id
               WHERE p.uniqueid = :u""",
            u=unit,
        )
        info = found[0] if found else None
        results = query(
            """SELECT party_abbreviation AS party, party_score AS score,
                      entered_by_user, date_entered
               FROM announced_pu_results WHERE polling_unit_uniqueid = :u
               ORDER BY result_id""",
            u=str(unit),
        )
    return render(request, "unit.html", lgas=get_lgas(), info=info, results=results,
                  unit=unit, saved=saved)


@app.get("/lga-total")
def lga_total(request: Request, lga: int | None = None):
    rows = []
    if lga is not None:
        # The total comes from polling units only
        totals = query(
            """SELECT r.party_abbreviation AS party, SUM(r.party_score) AS total
               FROM announced_pu_results r
               JOIN polling_unit p ON CAST(p.uniqueid AS TEXT) = r.polling_unit_uniqueid
               WHERE p.lga_id = :l
               GROUP BY r.party_abbreviation ORDER BY total DESC""",
            l=lga,
        )
        # Used for comparison only. lga_name in this table holds the lga_id.
        announced = query(
            """SELECT party_abbreviation AS party, SUM(party_score) AS total
               FROM announced_lga_results WHERE lga_name = :l
               GROUP BY party_abbreviation""",
            l=str(lga),
        )
        official = {a["party"]: a["total"] for a in announced}
        rows = [{**t, "announced": official.get(t["party"])} for t in totals]
    return render(request, "lga.html", lgas=get_lgas(), rows=rows, selected=lga)


@app.get("/new-result")
def new_result(request: Request):
    return render(request, "new.html", lgas=get_lgas(), parties=get_parties(), form={}, error=None)


@app.post("/new-result")
async def save_result(request: Request):
    form = dict(await request.form())
    parties = get_parties()

    def fail(message):
        return render(request, "new.html", lgas=get_lgas(), parties=parties, form=form, error=message)

    try:
        lga_id, ward_id = int(form["lga"]), int(form["ward"])  # ward is ward.uniqueid
        scores = {p: int(form[f"score_{p}"]) for p in parties}
    except (KeyError, ValueError):
        return fail("Choose an LGA and ward, and enter a whole number for every party.")

    name = form.get("name", "").strip()
    number = form.get("number", "").strip()
    user = form.get("user", "").strip()
    if not (name and number and user):
        return fail("Fill in the polling unit name, number and your name.")
    if len(name) > 50 or len(number) > 50 or len(user) > 50:
        return fail("Names and numbers must be 50 characters or fewer.")
    if any(score < 0 or score > 1_000_000 for score in scores.values()):
        return fail("Scores must be between 0 and 1,000,000.")

    ward = query("SELECT uniqueid, ward_id FROM ward WHERE lga_id = :l AND uniqueid = :w", l=lga_id, w=ward_id)
    if not ward:
        return fail("That ward does not belong to the chosen LGA.")
    ward_row, ward_id = ward[0], ward[0]["ward_id"]
    if query("SELECT 1 FROM polling_unit WHERE polling_unit_number = :n", n=number):
        return fail(f"Polling unit number {number} already exists.")

    stamp = {"user": user, "now": datetime.now(), "ip": request.client.host}

    # One transaction: the unit and all its scores are saved together or not at all
    with engine.begin() as conn:
        next_id = conn.execute(
            text("""SELECT COALESCE(MAX(polling_unit_id), 0) + 1 FROM polling_unit
                    WHERE lga_id = :l AND ward_id = :w"""),
            {"l": lga_id, "w": ward_id},
        ).scalar()
        unit_id = conn.execute(
            text("""INSERT INTO polling_unit
                    (polling_unit_id, ward_id, lga_id, uniquewardid, polling_unit_number,
                     polling_unit_name, entered_by_user, date_entered, user_ip_address)
                    VALUES (:pid, :w, :l, :uw, :number, :name, :user, :now, :ip)
                    RETURNING uniqueid"""),
            {"pid": next_id, "w": ward_id, "l": lga_id, "uw": ward_row["uniqueid"],
             "number": number, "name": name, **stamp},
        ).scalar()
        conn.execute(
            text("""INSERT INTO announced_pu_results
                    (polling_unit_uniqueid, party_abbreviation, party_score,
                     entered_by_user, date_entered, user_ip_address)
                    VALUES (:unit, :party, :score, :user, :now, :ip)"""),
            [{"unit": str(unit_id), "party": p, "score": s, **stamp} for p, s in scores.items()],
        )
    return RedirectResponse(f"/polling-unit?unit={unit_id}&saved=true", status_code=303)
