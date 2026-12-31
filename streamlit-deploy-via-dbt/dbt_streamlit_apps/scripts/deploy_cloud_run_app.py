"""Deploy the Streamlit apps dbt queued on BigQuery, as private Cloud Run services.

Cloud Run cannot be created from SQL, so on BigQuery the dbt `streamlit`
materialisation writes the app's deploy row and leaves it QUEUED. This script is
the deployer that row is queued for. For each QUEUED row it:

  1. writes the container folder: the main file exactly as dbt stored it, its
     .streamlit/config.toml, a pinned requirements.txt, a Dockerfile and the
     ignore files;
  2. runs `gcloud run deploy --source` from that folder: private, as the
     runtime service account, scale 0 to 1;
  3. marks the row DEPLOYED with the service URL.

Authentication is your own gcloud login and Application Default Credentials. No
service account key is created, read or stored. Cloud Run runs the service as
the attached runtime service account, which can read the marts dataset only.

    python -I scripts/deploy_cloud_run_app.py                       build and deploy every QUEUED app
    python -I scripts/deploy_cloud_run_app.py --build-only          write the folder, deploy nothing
    python -I scripts/deploy_cloud_run_app.py --app app_service_desk --out D:/build

Run the built folder locally against BigQuery with:

    $env:PROJECT_ID = "<project>"; $env:BQ_DATASET = "dp"
    streamlit run <out>/<app>/<main_file>
"""

# ====================IMPORTS====================
from __future__ import annotations

import argparse
import json
import os
import pathlib
import shutil
import subprocess
from importlib.metadata import version

from google.cloud import bigquery

# ====================CONFIG====================
SNOWFLAKE_ONLY_PACKAGES = ("snowflake-",)
# The Cloud Run image reads BigQuery; pin these to the versions dbt was built with.
BIGQUERY_PACKAGES = ("google-cloud-bigquery", "db-dtypes", "pyarrow")
APP_FILES_KEPT = (".streamlit/config.toml",)
MAX_BYTES = 1_000_000_000

DOCKERFILE = """FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY . .
CMD exec streamlit run {main_file} --server.port=$PORT --server.address=0.0.0.0 --server.headless=true --browser.gatherUsageStats=false
"""
IGNORE = ".venv/\n__pycache__/\n*.duckdb\ntarget/\n"


# ====================ARGUMENTS====================
def parse_args():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--project", default=os.environ.get("PROJECT_ID"))
    parser.add_argument("--dataset", default=os.environ.get("BQ_DATASET", "dp"))
    parser.add_argument("--region", default=os.environ.get("REGION", "us-central1"))
    parser.add_argument("--service", default="dbt-visual-layer", help="Cloud Run service name")
    parser.add_argument("--runtime-sa", default=os.environ.get("RUNTIME_SA"))
    parser.add_argument("--target-name", default="bigquery", help="dbt target.name the rows were written by")
    parser.add_argument("--app", help="deploy only this app_name")
    parser.add_argument("--out", default=str(pathlib.Path.cwd() / "build"), help="where to write the folder")
    parser.add_argument("--build-only", action="store_true", help="write the folder; do not deploy")
    parser.add_argument("--include-queued-and-deployed", action="store_true",
                        help="also rebuild rows already DEPLOYED (for a redeploy of the same hash)")
    args = parser.parse_args()
    if not args.project:
        parser.error("set PROJECT_ID or pass --project")
    if not args.build_only and not args.runtime_sa:
        args.runtime_sa = f"sa-streamlit@{args.project}.iam.gserviceaccount.com"
    return args


# ====================BUILD====================
def build_folder(row: dict, out: pathlib.Path) -> pathlib.Path:
    folder = out / row["app_name"]
    if folder.exists():
        shutil.rmtree(folder)
    stored = json.loads(row["app_files"] or "{}")
    files = {row["main_file"]: row["app_source"]}
    files.update({p: stored[p] for p in APP_FILES_KEPT if p in stored})

    packages = [p.strip() for p in stored.get("requirements.txt", "").splitlines() if p.strip()]
    packages = [p for p in packages if not p.startswith(SNOWFLAKE_ONLY_PACKAGES)]
    names = {p.split("==")[0].lower() for p in packages}
    packages += [f"{p}=={version(p)}" for p in BIGQUERY_PACKAGES if p not in names]
    files["requirements.txt"] = "\n".join(packages) + "\n"
    files["Dockerfile"] = DOCKERFILE.format(main_file=row["main_file"])
    files[".dockerignore"] = IGNORE
    files[".gcloudignore"] = IGNORE

    for path, content in files.items():
        target = folder / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content.encode("utf-8"))      # bytes: no newline translation on Windows
        print(f"    wrote {path} ({len(content.encode('utf-8')):,} bytes)")
    return folder


# ====================DEPLOY====================
def gcloud(*args: str) -> str:
    exe = shutil.which("gcloud") or shutil.which("gcloud.cmd")
    if not exe:
        raise SystemExit("gcloud is not on PATH")
    result = subprocess.run([exe, *args], capture_output=True, text=True)
    if result.returncode != 0:
        raise SystemExit(f"gcloud {' '.join(args[:3])} failed:\n{result.stderr[-3000:]}")
    return result.stdout.strip()


def deploy(folder: pathlib.Path, args) -> str:
    print(f"    gcloud run deploy {args.service} --source {folder} (Cloud Build, a few minutes)")
    gcloud("run", "deploy", args.service, "--source", str(folder), "--region", args.region,
           "--service-account", args.runtime_sa, "--no-allow-unauthenticated",
           "--min-instances", "0", "--max-instances", "1", "--cpu", "1", "--memory", "1Gi",
           "--timeout", "3600", "--session-affinity",
           "--set-env-vars", f"PROJECT_ID={args.project},BQ_DATASET={args.dataset}",
           "--quiet")
    return gcloud("run", "services", "describe", args.service, "--region", args.region,
                  "--format", "value(status.url)")


# ====================MAIN====================
def main() -> None:
    args = parse_args()
    client = bigquery.Client(project=args.project, location="US")
    cfg = lambda params: bigquery.QueryJobConfig(maximum_bytes_billed=MAX_BYTES, query_parameters=params)  # noqa: E731
    table = f"`{args.project}.{args.dataset}.dbt_streamlit_deploy`"

    statuses = ["QUEUED", "DEPLOYED"] if args.include_queued_and_deployed else ["QUEUED"]
    where = "target_name = @target and status in unnest(@statuses)" + (" and app_name = @app" if args.app else "")
    params = [bigquery.ScalarQueryParameter("target", "STRING", args.target_name),
              bigquery.ArrayQueryParameter("statuses", "STRING", statuses)]
    if args.app:
        params.append(bigquery.ScalarQueryParameter("app", "STRING", args.app))
    rows = [dict(r) for r in client.query(
        f"select app_name, app_source, source_hash, main_file, app_files from {table} where {where}",
        job_config=cfg(params)).result()]
    if not rows:
        print(f"Nothing {'/'.join(statuses)} for target {args.target_name}. Run `dbt build --target {args.target_name}` first.")
        return

    for row in rows:
        print(f"{row['app_name']} -> Cloud Run service {args.service}, hash {row['source_hash']}")
        folder = build_folder(row, pathlib.Path(args.out))
        if args.build_only:
            print(f"    built {folder}; not deployed (--build-only)")
            continue
        url = deploy(folder, args)
        client.query(
            f"update {table} set status = 'DEPLOYED', app_url = @url, message = @message, "
            "deployed_at = current_timestamp() "
            "where app_name = @app and target_name = @target and source_hash = @hash",
            job_config=cfg([
                bigquery.ScalarQueryParameter("url", "STRING", url),
                bigquery.ScalarQueryParameter("message", "STRING",
                                              f"Cloud Run service {args.service} in {args.region}, private, "
                                              f"runs as {args.runtime_sa}, deployed from hash {row['source_hash']}"),
                bigquery.ScalarQueryParameter("app", "STRING", row["app_name"]),
                bigquery.ScalarQueryParameter("target", "STRING", args.target_name),
                bigquery.ScalarQueryParameter("hash", "STRING", row["source_hash"]),
            ])).result()
        print(f"    DEPLOYED {url} (private: reach it with `gcloud run services proxy {args.service} "
              f"--region {args.region} --port 8501`)")


if __name__ == "__main__":
    main()
