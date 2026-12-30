const lga = document.getElementById("lga");
const ward = document.getElementById("ward");
const unit = document.getElementById("unit");

function fill(select, placeholder, items) {
  select.replaceChildren(new Option(placeholder, ""));
  items.forEach(([value, label]) => select.add(new Option(label, value)));
  select.disabled = items.length === 0;
}

if (lga && ward) {
  let data = { wards: [], units: [] };

  const fillUnits = () => {
    if (!unit) return;
    const listed = new Set(data.wards.map((w) => String(w.ward_id)));
    const matches = data.units.filter((u) =>
      ward.value === "other" ? !listed.has(String(u.ward_id)) : String(u.ward_id) === ward.value
    );
    fill(unit, matches.length ? "Select polling unit" : "No polling units", matches.map((u) => [
      u.uniqueid,
      `${u.polling_unit_name || "Unnamed"} ${u.polling_unit_number || ""}${u.has_results ? "" : " (no result)"}`,
    ]));
  };

  const loadLga = async () => {
    fill(ward, "Select ward", []);
    if (unit) fill(unit, "Select polling unit", []);
    if (!lga.value) return;
    const chosen = lga.value;
    const response = await fetch(`/api/lgas/${chosen}`);
    if (!response.ok || chosen !== lga.value) return;
    data = await response.json();

    // Some ward ids appear twice, so join their names into one option
    const wards = new Map();
    data.wards.forEach((w) => {
      const name = wards.get(w.ward_id);
      wards.set(w.ward_id, name ? `${name} / ${w.ward_name}` : w.ward_name);
    });
    const options = [...wards];
    // Many polling units point to a ward that is not in the ward table
    if (unit && data.units.some((u) => !wards.has(u.ward_id))) {
      options.push(["other", "Ward not listed"]);
    }
    fill(ward, "Select ward", options);
  };

  lga.addEventListener("change", loadLga);
  ward.addEventListener("change", fillUnits);

  // Keep the choices after a form error
  if (lga.dataset.value) {
    lga.value = lga.dataset.value;
    loadLga().then(() => (ward.value = ward.dataset.value));
  }
}
