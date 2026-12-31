"""Run an app locally, exactly as dbt stored it, against the DuckDB build.

The app source is read back out of DBT_STREAMLIT_DEPLOY, not from the .py file,
and run unchanged. Only st.connection("snowflake") is replaced, by a stand-in
whose session answers the app's SQL from the local DuckDB file with
Snowflake-style uppercase column names. A preview, not the Snowflake deployment.

    dbt build --target duckdb
    streamlit run scripts/preview_local.py                      # app_service_desk
    streamlit run scripts/preview_local.py -- app_other_name    # any other app model
"""

import pathlib
import sys

import duckdb
import streamlit as st

ROOT = pathlib.Path(__file__).resolve().parents[1]
DB = ROOT / "dbt_streamlit_apps.duckdb"
APP_NAME = next((a for a in sys.argv[1:] if not a.endswith(".py")), "app_service_desk")

_con = duckdb.connect(str(DB), read_only=True)
_row = _con.execute(
    "select app_source from main.dbt_streamlit_deploy where app_name = ? and status = 'DEPLOYED'",
    [APP_NAME],
).fetchone()
if _row is None:
    sys.exit(f"No DEPLOYED row for {APP_NAME} in {DB}. Run `dbt build --target duckdb` first.")


class _Result:
    def __init__(self, sql):
        self._sql = sql

    def to_pandas(self):
        frame = _con.execute(self._sql).df()
        frame.columns = [c.upper() for c in frame.columns]
        return frame


class _Session:
    def sql(self, query):
        return _Result(query)

    def get_current_database(self):
        return DB.stem

    def get_current_schema(self):
        return "main"


class _Connection:
    def session(self):
        return _Session()


st.connection = lambda name, **kwargs: _Connection()

exec(compile(_row[0], f"{APP_NAME}.py (read from DBT_STREAMLIT_DEPLOY)", "exec"), {"__name__": "__main__"})
