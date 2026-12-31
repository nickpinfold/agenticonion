# ====================BOOTSTRAP====================
# One-off Snowflake setup for this project. Creates the database, schema and the
# app stage, then runs the deploy table DDL (01) and the deploy procedure (02).
#
# Connection settings come from the same environment variables the dbt `snowflake`
# target reads (see profiles.yml). Key-pair auth only: no password anywhere.
#
#   python -I snowflake/run_bootstrap.py              warehouse runtime objects
#   python -I snowflake/run_bootstrap.py --container  also a compute pool and PyPI egress
#
# Every statement is printed with its first result rows.
import argparse
import os
import pathlib
import sys

import snowflake.connector
from cryptography.hazmat.primitives import serialization

HERE = pathlib.Path(__file__).resolve().parent


def env(name: str, default: str | None = None) -> str:
    value = os.environ.get(name, default)
    if not value:
        sys.exit(f"Set {name} (see README, 'Snowflake').")
    return value


parser = argparse.ArgumentParser()
parser.add_argument("--container", action="store_true",
                    help="also create a compute pool and a PyPI external access integration")
args = parser.parse_args()

DATABASE = env("SNOWFLAKE_DATABASE", "DBT_STREAMLIT_APPS")
SCHEMA = env("SNOWFLAKE_SCHEMA", "DEV")
WAREHOUSE = env("SNOWFLAKE_WAREHOUSE", "COMPUTE_WH")
KEY = pathlib.Path(env("SNOWFLAKE_PRIVATE_KEY_PATH"))

# ====================CONNECT====================
pkey = serialization.load_pem_private_key(KEY.read_bytes(), password=None)
conn = snowflake.connector.connect(
    account=env("SNOWFLAKE_ACCOUNT"),
    user=env("SNOWFLAKE_USER"),
    role=env("SNOWFLAKE_ROLE", "SYSADMIN"),
    warehouse=WAREHOUSE,
    server_session_keep_alive=False,
    private_key=pkey.private_bytes(
        serialization.Encoding.DER,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ),
)
cur = conn.cursor()


def run(sql: str) -> list:
    print(f"\n>>> {sql.strip().splitlines()[0][:120]}")
    rows = cur.execute(sql).fetchall()
    for r in rows[:5]:
        print("    ", r)
    return rows


# ====================OBJECTS====================
run("select current_account(), current_user(), current_role(), current_version()")
run(f"create database if not exists {DATABASE}")
run(f"create schema if not exists {DATABASE}.{SCHEMA}")
run(f"use schema {DATABASE}.{SCHEMA}")
run("create stage if not exists DBT_REPO directory = (enable = true) "
    "comment = 'Streamlit app files written by SP_DEPLOY_STREAMLIT'")

if args.container:
    # Container runtime: a compute pool to run the app, and PyPI egress so
    # requirements.txt can install. Trial accounts refuse the integration
    # (509009 "External access is not supported for trial accounts").
    run(
        "create compute pool if not exists STREAMLIT_POOL min_nodes = 1 max_nodes = 1 "
        "instance_family = CPU_X64_XS auto_resume = true auto_suspend_secs = 300 "
        "initially_suspended = true comment = 'Streamlit container runtime apps'"
    )
    try:
        run(
            "create external access integration if not exists PYPI_ACCESS_INTEGRATION "
            "allowed_network_rules = (snowflake.external_access.pypi_rule) enabled = true "
            "comment = 'PyPI egress for Streamlit container runtime package installs'"
        )
    except snowflake.connector.errors.ProgrammingError as exc:
        print(f"    SKIPPED: {exc.msg.strip()}")

# ====================DEPLOY_TABLE_AND_PROCEDURE====================
for name in ("01_dbt_streamlit_deploy_table.sql", "02_sp_deploy_streamlit.sql"):
    text = (HERE / name).read_text(encoding="utf-8")
    for stmt in conn.execute_string(text, remove_comments=True):
        print(f"\n>>> [{name}] {(stmt.query or '').strip().splitlines()[0][:100]}")
        print("    ", stmt.fetchall()[:2])

run("show procedures like 'SP_DEPLOY_STREAMLIT'")
run("describe table DBT_STREAMLIT_DEPLOY")
conn.close()
print("\nBOOTSTRAP OK")
