-- ====================SP_DEPLOY_STREAMLIT====================
-- Deploys one Streamlit app from a row in DBT_STREAMLIT_DEPLOY.
--
-- Proven on a Snowflake trial account with dbt 1.12.7 + dbt-snowflake 1.12.5 and a
-- patched dbt v2 engine. There is no SYSTEM$ function for an app URL; it is built
-- from SHOW STREAMLITS (see APP_URL below).
--
-- Called by the dbt `streamlit` materialisation as:
--     CALL SP_DEPLOY_STREAMLIT('app_service_desk', '<md5>', 'snowflake');
--
-- It owns every side effect: writing the stage folder (main file plus the
-- .streamlit/config.toml, requirements.txt, pyproject.toml and environment.yml
-- manifests), creating the app object, adding the live version and applying
-- grants. The dbt macro only writes the row and calls this.
--
-- CREATE ... FROM the stage folder, with RUNTIME_NAME + COMPUTE_POOL for the
-- container runtime, QUERY_WAREHOUSE and EXTERNAL_ACCESS_INTEGRATIONS, then
-- ALTER STREAMLIT ... ADD LIVE VERSION FROM LAST.

create or replace procedure SP_DEPLOY_STREAMLIT(
    APP_NAME        varchar,
    SOURCE_HASH     varchar,
    TARGET_NAME     varchar
)
returns variant
language python
runtime_version = '3.11'
packages = ('snowflake-snowpark-python')
handler = 'main'
execute as caller
as
$$
import io
import json


def failed(message):
    return {"status": "FAILED", "message": message, "app_url": None}


def main(session, app_name, source_hash, target_name):
    # ====================READ_THE_DEPLOY_ROW====================
    rows = session.sql(
        """
        select APP_SOURCE, STAGE_PATH, APP_TITLE, MAIN_FILE, QUERY_WAREHOUSE,
               APP_RUNTIME, RUNTIME_NAME, COMPUTE_POOL, EXTERNAL_ACCESS,
               APP_FILES, APP_GRANTS
        from DBT_STREAMLIT_DEPLOY
        where APP_NAME = ? and TARGET_NAME = ? and SOURCE_HASH = ?
        """,
        params=[app_name, target_name, source_hash],
    ).collect()

    if not rows:
        return failed(f"no DBT_STREAMLIT_DEPLOY row for {app_name}/{target_name} at hash {source_hash}")

    row = rows[0]
    stage_path = row["STAGE_PATH"]          # @DB.SCHEMA.STAGE/folder/main.py
    main_file = row["MAIN_FILE"] or f"{app_name}.py"
    query_warehouse = row["QUERY_WAREHOUSE"]
    app_runtime = (row["APP_RUNTIME"] or "warehouse").lower()
    runtime_name = row["RUNTIME_NAME"]
    compute_pool = row["COMPUTE_POOL"]
    external_access = [e.strip() for e in (row["EXTERNAL_ACCESS"] or "").split(",") if e.strip()]
    app_files = json.loads(row["APP_FILES"]) if row["APP_FILES"] else {}

    # '@DB.SCHEMA.STAGE/folder/file.py' -> the app's stage folder.
    root_location, _, _ = stage_path.rpartition("/")

    if app_runtime == "container" and not (compute_pool and runtime_name):
        return failed("app_runtime 'container' needs runtime_name and compute_pool")

    # ====================WRITE_THE_STAGE_FOLDER====================
    files = {main_file: row["APP_SOURCE"], **app_files}
    for rel_path, content in sorted(files.items()):
        session.file.put_stream(
            io.BytesIO(content.encode("utf-8")),
            f"{root_location}/{rel_path}",
            auto_compress=False,
            overwrite=True,
        )

    # ====================CREATE_THE_APP====================
    ddl = [
        f"create or replace streamlit {app_name}",
        f"  from '{root_location}'",
        f"  main_file = '{main_file}'",
    ]
    # Always name the runtime. Left out, Snowflake now puts a NEW app on the
    # container runtime and the account's DEFAULT_STREAMLIT_COMPUTE_POOL, which
    # installs from PyPI and fails where there is no PyPI egress (found 3 Dec 2026).
    if app_runtime == "container":
        ddl.append(f"  runtime_name = '{runtime_name}'")
        ddl.append(f"  compute_pool = {compute_pool}")
    else:
        ddl.append("  runtime_name = 'SYSTEM$WAREHOUSE_RUNTIME'")
    if query_warehouse:
        ddl.append(f"  query_warehouse = {query_warehouse}")
    if external_access:
        ddl.append(f"  external_access_integrations = ({', '.join(external_access)})")
    if row["APP_TITLE"]:
        title = row["APP_TITLE"].replace("'", "''")
        ddl.append(f"  title = '{title}'")
    ddl.append(f"  comment = 'Deployed by dbt from hash {source_hash}'")

    session.sql("\n".join(ddl)).collect()

    # ====================PUBLISH====================
    # Without a live version the app has nothing to serve.
    session.sql(f"alter streamlit {app_name} add live version from last").collect()

    # ====================APPLY_GRANTS====================
    # Mapped from the standard dbt `grants` config. Object-level only: no
    # schema-level FUTURE grants. A role given USAGE on a container app
    # also needs USAGE on its compute pool and external access integrations.
    granted = []
    grants = row["APP_GRANTS"]
    if grants:
        if isinstance(grants, str):
            grants = json.loads(grants)
        for privilege, roles in (grants or {}).items():
            for role in roles or []:
                session.sql(f"grant {privilege} on streamlit {app_name} to role {role}").collect()
                granted.append(f"{privilege}->{role}")
                if privilege.lower() == "usage" and app_runtime == "container":
                    session.sql(f"grant usage on compute pool {compute_pool} to role {role}").collect()
                    for eai in external_access:
                        session.sql(f"grant usage on integration {eai} to role {role}").collect()

    # ====================APP_URL====================
    # There is no SYSTEM$ function for an app URL. SHOW STREAMLITS gives the
    # fully qualified name; Snowsight opens an app at
    # app.snowflake.com/<org>/<account>/#/streamlit-apps/<DB>.<SCHEMA>.<NAME>.
    app_url = None
    shown = session.sql(f"show streamlits like '{app_name}'").collect()
    if shown:
        app = shown[0]
        ids = session.sql(
            "select current_organization_name() as ORG, current_account_name() as ACCT"
        ).collect()[0]
        app_url = (
            f"https://app.snowflake.com/{ids['ORG'].lower()}/{ids['ACCT'].lower()}"
            f"/#/streamlit-apps/{app['database_name']}.{app['schema_name']}.{app['name']}"
        )

    return {
        "status": "DEPLOYED",
        "message": f"streamlit {app_name} created or replaced from hash {source_hash} "
                   f"on the {app_runtime} runtime with {len(files)} files: {', '.join(sorted(files))}"
                   + (f"; grants {', '.join(granted)}" if granted else ""),
        "app_url": app_url,
    }
$$;

comment on procedure SP_DEPLOY_STREAMLIT(varchar, varchar, varchar) is
    'Deploys a Streamlit app from its DBT_STREAMLIT_DEPLOY row. Called by the dbt streamlit materialisation.';
