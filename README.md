# Delta State election results

FastAPI app for the three Bincom test questions.

## Run
1. In pgAdmin, create a database called `bincom`.
2. Open its Query Tool, load `bincom_test_postgres.sql` and run it.
3. `pip install -r requirements.txt`
4. Set `DATABASE_URL` to `postgresql+psycopg://postgres:YOUR_PASSWORD@localhost:5432/bincom_election`
5. `uvicorn main:app --reload` and open http://127.0.0.1:8000

`bincom_test_postgres.sql` is a PostgreSQL conversion of the supplied MySQL database.
## Note on the data
Some polling units reference some ward IDs that don't exist in the ward table.
I left the data unchanged and listed them under "Ward not listed".