"""Build the Streamlit app dbt queued as a static stlite bundle, for a Fabric App.

Microsoft Fabric has no Streamlit runtime, and a Fabric App cannot be created from
SQL. So on Fabric the dbt `streamlit` materialisation writes the app's deploy row and
leaves it QUEUED. This script is the deployer that row is queued for. It:

  1. reads the app source exactly as dbt stored it in the deploy table;
  2. exports each mart the app reads to <out>/data/<mart>.parquet, with a
     _manifest.json (rows, date columns, export time, dbt invocation id);
  3. writes <out>/index.html, which mounts the app with stlite (Streamlit on
     WebAssembly): the app runs in the browser and reads the snapshot files, so no
     database driver, token or server is involved;
  4. with --assets self, copies stlite's own build into <out>/stlite/ so only
     Pyodide comes from the CDN (sub-trial B).

The Rayfin CLI then publishes <out> as a Fabric App with protected access. The row
is not marked DEPLOYED here: the Fabric App URL is only known after `rayfin up`.

    python -I scripts/build_stlite_bundle.py --source fabric --out D:/work/stlite/dist
    python -I scripts/build_stlite_bundle.py --source duckdb --out build/stlite_dist

Fabric sign-in is your Azure CLI login (az login); the endpoint comes from
FABRIC_SQL_ENDPOINT. Nothing is stored.
"""

# ====================IMPORTS====================
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import pathlib
import shutil
import struct

import pandas as pd

# ====================CONFIG====================
STLITE_VERSION = "1.14.0"
MARTS = {
    # mart -> date columns the app parses
    "mart_sla_daily": ["created_date", "week_start", "month_start"],
    "mart_backlog_daily": ["calendar_date"],
    "mart_agent_monthly": ["resolved_month"],
    "fct_ticket": ["created_date"],
    "mart_ticket_location_monthly": ["month_start"],
}
# Streamlit comes with stlite. snowflake-* and database drivers do not exist in
# Pyodide. pandas and pyarrow are Pyodide's own builds, so they stay unpinned.
DROP_PACKAGES = ("streamlit", "snowflake-")
PYODIDE_OWN = ("pandas",)

INDEX_HTML = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{title}</title>
  <link rel="stylesheet" href="{asset_base}/stlite.css" />
  <style>body {{ margin: 0; }}</style>
</head>
<body>
  <div id="root"></div>
  <script type="module">
    // ====================MOUNT====================
    // stlite {stlite_version}. The app source is the file dbt stored, hash {source_hash}.
    import {{ mount }} from "{asset_base}/stlite.js";
    window.__stliteStart = performance.now();
    mount(
      {{
        requirements: {requirements},
        entrypoint: {entrypoint},
        files: {files},
        streamlitConfig: {{ "client.toolbarMode": "viewer", "browser.gatherUsageStats": false }},
      }},
      document.getElementById("root"),
    );
  </script>
</body>
</html>
"""


# ====================ARGUMENTS====================
def parse_args():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--source", choices=["fabric", "duckdb"], default="fabric")
    parser.add_argument("--duckdb-path", default="dbt_streamlit_apps.duckdb")
    parser.add_argument("--schema", default=os.environ.get("FABRIC_SCHEMA", "dp"))
    parser.add_argument("--target-name", default=None, help="dbt target.name of the deploy row (default: the source)")
    parser.add_argument("--app", default="app_service_desk")
    parser.add_argument("--out", required=True)
    parser.add_argument("--format", choices=["parquet", "csv"], default="parquet")
    parser.add_argument("--assets", choices=["cdn", "self"], default="cdn",
                        help="cdn: stlite from jsDelivr; self: stlite copied into the bundle")
    parser.add_argument("--stlite-build", help="unpacked @stlite/browser build folder, for --assets self")
    return parser.parse_args()


# ====================SOURCES====================
def fabric_connection():
    import pyodbc
    from azure.identity import AzureCliCredential

    token = AzureCliCredential().get_token("https://database.windows.net/.default").token.encode("utf-16-le")
    return pyodbc.connect(
        "Driver={ODBC Driver 18 for SQL Server};"
        f"Server={os.environ['FABRIC_SQL_ENDPOINT']},1433;"
        f"Database={os.environ.get('FABRIC_WAREHOUSE', 'poc_wh')};Encrypt=yes;",
        attrs_before={1256: struct.pack(f"<I{len(token)}s", len(token), token)},
    )


def read(conn, sql: str, params=()) -> pd.DataFrame:
    if "duckdb" in type(conn).__module__:
        return conn.execute(sql, list(params)).df()
    cur = conn.cursor()
    cur.execute(sql, *params)
    cols = [c[0] for c in cur.description]
    return pd.DataFrame.from_records(cur.fetchall(), columns=cols)


def deploy_row(conn, args) -> dict:
    frame = read(conn, f"select app_name, app_source, source_hash, main_file, app_title, app_files, status "
                       f"from {args.schema}.dbt_streamlit_deploy where app_name = ? and target_name = ?",
                 (args.app, args.target_name))
    if frame.empty:
        raise SystemExit(f"No deploy row for {args.app} on target {args.target_name}. Run dbt build first.")
    return frame.iloc[0].to_dict()


# ====================BUILD====================
def export_marts(conn, args, data_dir: pathlib.Path) -> dict:
    marts = {}
    for mart, dates in MARTS.items():
        frame = read(conn, f"select * from {args.schema}.{mart}")
        frame.columns = [c.lower() for c in frame.columns]
        for col in dates:
            frame[col] = pd.to_datetime(frame[col])
        for col in frame.columns:                       # T-SQL decimals arrive as Decimal objects
            if frame[col].dtype == object and frame[col].map(lambda v: v.__class__.__name__ == "Decimal").any():
                frame[col] = frame[col].astype(float)
        name = f"{mart}.{args.format}"
        if args.format == "parquet":
            frame.to_parquet(data_dir / name, index=False)
        else:
            frame.to_csv(data_dir / name, index=False)
        marts[mart] = {"file": name, "rows": len(frame), "dates": dates,
                       "bytes": (data_dir / name).stat().st_size}
        print(f"    {mart:32} {len(frame):>8,} rows  {(data_dir / name).stat().st_size:>10,} bytes")
    return marts


def requirements_for(row: dict) -> list[str]:
    stored = json.loads(row["app_files"] or "{}")
    packages = [p.strip() for p in stored.get("requirements.txt", "").splitlines() if p.strip()]
    keep = []
    for p in packages:
        name = p.split("==")[0].lower()
        if name.startswith(DROP_PACKAGES):
            continue
        keep.append(name if name in PYODIDE_OWN else p)
    return keep + ["pyarrow"]


def invocation_id(target: str) -> str | None:
    """The dbt invocation that built these marts: the last run, if it ran on this target."""
    path = pathlib.Path("target/run_results.json")
    if path.exists():
        results = json.loads(path.read_text(encoding="utf-8"))
        if results.get("args", {}).get("target") == target:
            return results["metadata"].get("invocation_id")
    return None


def main() -> None:
    args = parse_args()
    args.target_name = args.target_name or args.source
    out = pathlib.Path(args.out)
    # Empty the folder rather than remove it, so a local web server can keep serving it.
    out.mkdir(parents=True, exist_ok=True)
    for child in out.iterdir():
        shutil.rmtree(child) if child.is_dir() else child.unlink()
    data_dir = out / "data"
    data_dir.mkdir(parents=True)

    if args.source == "fabric":
        conn = fabric_connection()
    else:
        import duckdb
        conn = duckdb.connect(args.duckdb_path, read_only=True)
        args.schema = args.schema if args.schema != "dp" else "main"

    row = deploy_row(conn, args)
    print(f"{row['app_name']} (status {row['status']}, hash {row['source_hash']}) -> stlite bundle {out}")
    marts = export_marts(conn, args, data_dir)
    manifest = {"source": args.source, "schema": args.schema, "app": row["app_name"],
                "source_hash": row["source_hash"],
                "exported_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                "dbt_invocation_id": invocation_id(args.target_name), "marts": marts}
    (data_dir / "_manifest.json").write_bytes(json.dumps(manifest, indent=2).encode("utf-8"))

    main_file = row["main_file"]
    (out / main_file).write_bytes(row["app_source"].encode("utf-8"))   # bytes: no newline translation
    files = {main_file: {"url": f"./{main_file}"}, "data/_manifest.json": {"url": "./data/_manifest.json"}}
    files.update({f"data/{m['file']}": {"url": f"./data/{m['file']}"} for m in marts.values()})

    if args.assets == "self":
        if not args.stlite_build:
            raise SystemExit("--assets self needs --stlite-build <unpacked @stlite/browser/build>")
        shutil.copytree(args.stlite_build, out / "stlite", ignore=shutil.ignore_patterns("*.map"))
        asset_base = "./stlite"
    else:
        asset_base = f"https://cdn.jsdelivr.net/npm/@stlite/browser@{STLITE_VERSION}/build"

    html = INDEX_HTML.format(title=row["app_title"] or row["app_name"], asset_base=asset_base,
                             stlite_version=STLITE_VERSION, source_hash=row["source_hash"],
                             requirements=json.dumps(requirements_for(row)),
                             entrypoint=json.dumps(main_file), files=json.dumps(files, indent=10))
    (out / "index.html").write_bytes(html.encode("utf-8"))
    size = sum(p.stat().st_size for p in out.rglob("*") if p.is_file())
    print(f"    wrote index.html (stlite {STLITE_VERSION}, assets {args.assets}); bundle {size / 1e6:.1f} MB "
          f"uncompressed, requirements {requirements_for(row)}")


if __name__ == "__main__":
    main()
