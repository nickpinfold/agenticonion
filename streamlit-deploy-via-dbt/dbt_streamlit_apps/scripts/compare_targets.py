"""Compare the marts built on DuckDB with those built on Snowflake, Databricks, BigQuery or Fabric:
the same RAW and the same models must give the same numbers. One line per check.

    python -I scripts/compare_targets.py snowflake     (SNOWFLAKE_* settings from the environment)
    python -I scripts/compare_targets.py databricks    (CLI OAuth profile; DBX_HTTP_PATH from the environment)
    python -I scripts/compare_targets.py bigquery      (Application Default Credentials; PROJECT_ID from the environment)
    python -I scripts/compare_targets.py fabric        (Azure CLI sign-in; FABRIC_SQL_ENDPOINT from the environment)
"""
import os
import pathlib
import re
import struct
import sys

import duckdb

ROOT = pathlib.Path(__file__).resolve().parents[1]
CHECKS = {
    "fct_ticket rows": "select count(*) from fct_ticket",
    "response minutes, total": "select sum(response_minutes) from fct_ticket",
    "resolution minutes, total": "select sum(resolution_minutes) from fct_ticket",
    "response SLA met": "select sum(case when response_sla_met then 1 else 0 end) from fct_ticket",
    "resolution SLA met": "select sum(case when resolution_sla_met then 1 else 0 end) from fct_ticket",
    "open at extract": "select count(*) from fct_ticket where not is_resolved",
    "backlog ticket-days": "select sum(open_tickets) from mart_backlog_daily",
    "business days": "select sum(case when is_business_day then 1 else 0 end) from dim_date",
    "agent-months": "select count(*) from mart_agent_monthly",
    "sla_daily tickets": "select sum(tickets) from mart_sla_daily",
    "map tickets, res 8-10": "select sum(tickets) from mart_ticket_location_monthly",
    "map hexagons, res 9": "select count(distinct h3_index) from mart_ticket_location_monthly where h3_resolution = 9",
}


def snowflake_scalar():
    import snowflake.connector
    from cryptography.hazmat.primitives import serialization

    key = serialization.load_pem_private_key(pathlib.Path(os.environ["SNOWFLAKE_PRIVATE_KEY_PATH"]).read_bytes(), None)
    conn = snowflake.connector.connect(
        account=os.environ["SNOWFLAKE_ACCOUNT"], user=os.environ["SNOWFLAKE_USER"],
        role=os.environ.get("SNOWFLAKE_ROLE", "SYSADMIN"), warehouse=os.environ.get("SNOWFLAKE_WAREHOUSE", "COMPUTE_WH"),
        database=os.environ.get("SNOWFLAKE_DATABASE", "DBT_STREAMLIT_APPS"),
        schema=os.environ.get("SNOWFLAKE_SCHEMA", "DEV"), server_session_keep_alive=False,
        private_key=key.private_bytes(serialization.Encoding.DER, serialization.PrivateFormat.PKCS8,
                                      serialization.NoEncryption()),
    )
    return lambda sql: conn.cursor().execute(sql).fetchone()[0]


def databricks_scalar():
    from databricks.sdk import WorkspaceClient

    sys.path.insert(0, str(ROOT / "scripts"))
    from deploy_databricks_app import Warehouse

    warehouse_id = os.environ["DBX_HTTP_PATH"].rstrip("/").rsplit("/", 1)[-1]
    sql = Warehouse(WorkspaceClient(profile=os.environ.get("DBX_CLI_PROFILE", "poc")), warehouse_id,
                    os.environ.get("DBX_CATALOG", "workspace"), os.environ.get("DBX_SCHEMA", "poc"))
    return lambda statement: list(sql.run(statement)[0].values())[0]


def bigquery_scalar():
    from google.cloud import bigquery

    project = os.environ["PROJECT_ID"]
    dataset = os.environ.get("BQ_DATASET", "dp")
    client = bigquery.Client(project=project, location="US")
    cfg = bigquery.QueryJobConfig(maximum_bytes_billed=1_000_000_000, default_dataset=f"{project}.{dataset}")
    return lambda sql: list(client.query(sql, job_config=cfg).result())[0][0]


def fabric_scalar():
    import pyodbc
    from azure.identity import AzureCliCredential

    token = AzureCliCredential().get_token("https://database.windows.net/.default").token.encode("utf-16-le")
    conn = pyodbc.connect(
        "Driver={ODBC Driver 18 for SQL Server};"
        f"Server={os.environ['FABRIC_SQL_ENDPOINT']},1433;"
        f"Database={os.environ.get('FABRIC_WAREHOUSE', 'poc_wh')};Encrypt=yes;",
        attrs_before={1256: struct.pack(f"<I{len(token)}s", len(token), token)},
    )
    schema = os.environ.get("FABRIC_SCHEMA", "dp")

    def tsql(sql):
        # T-SQL has no boolean predicates on a bit column, and the user's default
        # schema is dbo, so qualify the marts.
        sql = re.sub(r"when (\w+) then", r"when \1 = 1 then", sql)
        sql = re.sub(r"where not (\w+)", r"where \1 = 0", sql)
        return re.sub(r"from (\w+)", rf"from {schema}.\1", sql)

    return lambda sql: conn.cursor().execute(tsql(sql)).fetchone()[0]


def main():
    target = sys.argv[1] if len(sys.argv) > 1 else "snowflake"
    remote = {"snowflake": snowflake_scalar, "databricks": databricks_scalar, "bigquery": bigquery_scalar,
              "fabric": fabric_scalar}[target]()
    local = duckdb.connect(str(ROOT / "dbt_streamlit_apps.duckdb"), read_only=True)
    mismatches = 0
    for name, sql in CHECKS.items():
        a = local.execute(sql).fetchone()[0]
        b = remote(sql)
        same = int(a) == int(b)
        mismatches += not same
        print(f"{'SAME' if same else 'DIFF'}  {name:<28} duckdb={int(a):>12,}  {target}={int(b):>12,}")
    print("ALL SAME" if mismatches == 0 else f"{mismatches} DIFFERENT")


if __name__ == "__main__":
    main()
