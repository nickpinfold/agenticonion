"""Deploy the Streamlit apps dbt queued on Databricks, as Databricks Apps.

A Databricks App cannot be created from SQL, so on Databricks the dbt `streamlit`
materialisation writes the app's deploy row and leaves it QUEUED. This script is
the deployer that row is queued for. For each QUEUED row it:

  1. writes the app folder: the main file exactly as dbt stored it, its
     .streamlit/config.toml, a requirements.txt and an app.yaml;
  2. uploads the folder to /Workspace/Users/<you>/apps/<app-name>/;
  3. creates the App if it does not exist, with the SQL warehouse as a resource
     (CAN_USE), and starts its compute if it is stopped;
  4. grants the App's service principal read access to the marts schema;
  5. deploys, then marks the row DEPLOYED with the App's URL.

Authentication is the Databricks CLI OAuth profile (`databricks auth login`), so no
token is read or stored here.

    python -I scripts/deploy_databricks_app.py                 every QUEUED app
    python -I scripts/deploy_databricks_app.py --app app_service_desk
"""

from __future__ import annotations

import argparse
import json
import os
import time

from databricks.sdk import WorkspaceClient
from databricks.sdk.errors import BadRequest, NotFound
from databricks.sdk.service.apps import (
    App,
    AppDeployment,
    AppResource,
    AppResourceSqlWarehouse,
    AppResourceSqlWarehouseSqlWarehousePermission,
)
from databricks.sdk.service.sql import StatementParameterListItem, StatementState
from databricks.sdk.service.workspace import ImportFormat

# Files from the deploy row that a Databricks App uses. environment.yml and
# pyproject.toml are Snowflake runtime manifests; a Databricks App reads
# requirements.txt, which this script writes for it.
APP_FILES_KEPT = (".streamlit/config.toml",)
SNOWFLAKE_ONLY_PACKAGES = ("snowflake-",)
DATABRICKS_PACKAGES = ("databricks-sql-connector", "databricks-sdk")


def parse_args():
    http_path = os.environ.get("DBX_HTTP_PATH", "")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--profile", default=os.environ.get("DBX_CLI_PROFILE", "poc"))
    parser.add_argument("--warehouse-id", default=http_path.rstrip("/").rsplit("/", 1)[-1] or None)
    parser.add_argument("--catalog", default=os.environ.get("DBX_CATALOG", "workspace"))
    parser.add_argument("--schema", default=os.environ.get("DBX_SCHEMA", "poc"))
    parser.add_argument("--target-name", default="databricks", help="dbt target.name the rows were written by")
    parser.add_argument("--app", help="deploy only this app_name")
    args = parser.parse_args()
    if not args.warehouse_id:
        parser.error("set DBX_HTTP_PATH or pass --warehouse-id")
    return args


class Warehouse:
    """SQL through the statement execution API, as the signed-in user."""

    def __init__(self, client: WorkspaceClient, warehouse_id: str, catalog: str, schema: str):
        self.client, self.warehouse_id, self.catalog, self.schema = client, warehouse_id, catalog, schema

    def run(self, statement: str, **params) -> list[dict]:
        response = self.client.statement_execution.execute_statement(
            warehouse_id=self.warehouse_id,
            statement=statement,
            catalog=self.catalog,
            schema=self.schema,
            parameters=[StatementParameterListItem(name=k, value=v) for k, v in params.items()],
            wait_timeout="50s",
        )
        while response.status.state in (StatementState.PENDING, StatementState.RUNNING):
            time.sleep(2)
            response = self.client.statement_execution.get_statement(response.statement_id)
        if response.status.state != StatementState.SUCCEEDED:
            raise RuntimeError(f"{statement.split()[0]} failed: {response.status.error}")
        if not response.manifest or not response.result or not response.result.data_array:
            return []
        columns = [c.name for c in response.manifest.schema.columns]
        return [dict(zip(columns, row)) for row in response.result.data_array]


def app_name_for(dbt_app_name: str) -> str:
    """Databricks App names are lowercase letters, digits and hyphens."""
    return dbt_app_name.lower().replace("_", "-")[:30]


def build_files(row: dict, catalog: str, schema: str) -> dict[str, str]:
    stored = json.loads(row["app_files"] or "{}")
    files = {row["main_file"]: row["app_source"]}
    files.update({path: stored[path] for path in APP_FILES_KEPT if path in stored})

    packages = [p.strip() for p in stored.get("requirements.txt", "").splitlines() if p.strip()]
    packages = [p for p in packages if not p.startswith(SNOWFLAKE_ONLY_PACKAGES)]
    packages += [p for p in DATABRICKS_PACKAGES if p not in packages]
    files["requirements.txt"] = "\n".join(packages) + "\n"

    files["app.yaml"] = (
        f'command: ["streamlit", "run", "{row["main_file"]}"]\n'
        "env:\n"
        "  - name: DATABRICKS_WAREHOUSE_ID\n"
        "    valueFrom: sql-warehouse\n"
        "  - name: APP_CATALOG\n"
        f"    value: {catalog}\n"
        "  - name: APP_SCHEMA\n"
        f"    value: {schema}\n"
        "  - name: STREAMLIT_BROWSER_GATHER_USAGE_STATS\n"
        '    value: "false"\n'
    )
    return files


def upload(client: WorkspaceClient, folder: str, files: dict[str, str]) -> None:
    for path, content in sorted(files.items()):
        target = f"{folder}/{path}"
        client.workspace.mkdirs(target.rsplit("/", 1)[0])
        client.workspace.upload(target, content.encode("utf-8"), format=ImportFormat.AUTO, overwrite=True)
        print(f"    uploaded {path} ({len(content.encode('utf-8')):,} bytes)")


def ensure_app(client: WorkspaceClient, name: str, title: str, warehouse_id: str) -> App:
    warehouse = AppResource(
        name="sql-warehouse",
        sql_warehouse=AppResourceSqlWarehouse(
            id=warehouse_id, permission=AppResourceSqlWarehouseSqlWarehousePermission.CAN_USE
        ),
    )
    try:
        app = client.apps.get(name)
        print(f"    app {name} exists")
    except NotFound:
        print(f"    creating app {name} (this starts its compute; a few minutes)")
        app = client.apps.create_and_wait(App(name=name, description=f"{title}, deployed by dbt", resources=[warehouse]))
    state = getattr(getattr(app, "compute_status", None), "state", None)
    if state is not None and state.value != "ACTIVE":
        print(f"    compute is {state.value}: starting")
        app = client.apps.start_and_wait(name)
    return app


def deploy_when_free(client: WorkspaceClient, name: str, folder: str, wait_seconds: int = 900):
    """Deploy, waiting out a deployment already in progress. Starting a stopped
    App re-runs its last deployment, and a new one is refused until that ends."""
    deadline = time.time() + wait_seconds
    while True:
        try:
            return client.apps.deploy_and_wait(name, AppDeployment(source_code_path=folder))
        except BadRequest as e:
            if "active deployment in progress" not in str(e) or time.time() > deadline:
                raise
            print("    a deployment is already in progress; waiting 20 s")
            time.sleep(20)


def grant_read(sql: Warehouse, principal: str, catalog: str, schema: str) -> None:
    for statement in (
        f"grant use catalog on catalog `{catalog}` to `{principal}`",
        f"grant use schema on schema `{catalog}`.`{schema}` to `{principal}`",
        f"grant select on schema `{catalog}`.`{schema}` to `{principal}`",
    ):
        sql.run(statement)
        print(f"    {statement}")


def main() -> None:
    args = parse_args()
    client = WorkspaceClient(profile=args.profile)
    me = client.current_user.me().user_name
    sql = Warehouse(client, args.warehouse_id, args.catalog, args.schema)

    filters = "target_name = :target and status = 'QUEUED'" + (" and app_name = :app" if args.app else "")
    params = {"target": args.target_name, **({"app": args.app} if args.app else {})}
    rows = sql.run(
        "select app_name, model_name, app_source, source_hash, app_title, main_file, app_files "
        f"from dbt_streamlit_deploy where {filters}",
        **params,
    )
    if not rows:
        print(f"Nothing QUEUED for target {args.target_name}. Run `dbt build --target {args.target_name}` first.")
        return

    for row in rows:
        name = app_name_for(row["app_name"])
        folder = f"/Workspace/Users/{me}/apps/{name}"
        print(f"{row['app_name']} -> Databricks App {name}, hash {row['source_hash']}")

        files = build_files(row, args.catalog, args.schema)
        upload(client, folder, files)
        app = ensure_app(client, name, row["app_title"] or row["app_name"], args.warehouse_id)
        grant_read(sql, app.service_principal_client_id, args.catalog, args.schema)

        print("    deploying")
        deployment = deploy_when_free(client, name, folder)
        status = deployment.status.state.value if deployment.status and deployment.status.state else "UNKNOWN"
        message = deployment.status.message if deployment.status else ""
        url = getattr(client.apps.get(name), "url", None)
        print(f"    deployment {deployment.deployment_id}: {status} {message or ''}".rstrip())

        if status == "SUCCEEDED":
            sql.run(
                "update dbt_streamlit_deploy set status = 'DEPLOYED', app_url = :url, "
                "message = :message, deployed_at = current_timestamp() "
                "where app_name = :app and target_name = :target and source_hash = :hash",
                url=url or "",
                message=f"Databricks App {name} deployed from hash {row['source_hash']} with {len(files)} files: "
                        + ", ".join(sorted(files)),
                app=row["app_name"],
                target=args.target_name,
                hash=row["source_hash"],
            )
            print(f"    DEPLOYED {url}")
        else:
            raise SystemExit(f"Deployment of {name} ended {status}: {message}")


if __name__ == "__main__":
    main()
