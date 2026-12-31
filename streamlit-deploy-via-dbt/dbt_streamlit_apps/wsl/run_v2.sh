#!/usr/bin/env bash
# Build this project with a patched dbt v2 engine (the one that lets a Python model
# use a custom materialisation), on DuckDB and optionally Snowflake.
#
#   wsl -d Ubuntu-24.04 -u root --exec bash /mnt/c/.../dbt_streamlit_apps/wsl/run_v2.sh [snowflake]
#
# DBT_V2 points at the patched binary. For the Snowflake target, export the same
# SNOWFLAKE_* variables as on Windows; SNOWFLAKE_PRIVATE_KEY_SRC is copied into
# WSL with mode 600.
set -uo pipefail
export PATH=/root/.cargo/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
export NO_COLOR=1

SRC="$(cd "$(dirname "$0")/.." && pwd)"
D="${DBT_V2:-/root/bin/dbt-patched}"
W=/root/dbt_streamlit_apps_v2

rm -rf "$W"; mkdir -p "$W"
tar -C "$SRC" --exclude=.venv --exclude=target --exclude=logs --exclude='*.duckdb' --exclude='*.duckdb.wal' \
    --exclude=.git -cf - . | tar -C "$W" -xf -
cd "$W"

"$D" --version
echo "##### duckdb: build #####";       "$D" build --profiles-dir . --target duckdb; echo "exit=$?"
echo "##### duckdb: build again #####"; "$D" build --profiles-dir . --target duckdb -s app_service_desk; echo "exit=$?"

if [ "${1:-}" = "snowflake" ]; then
    mkdir -p /root/.snowflake/dbt_streamlit_apps
    install -m 600 "$SNOWFLAKE_PRIVATE_KEY_SRC" /root/.snowflake/dbt_streamlit_apps/rsa_key.p8
    export SNOWFLAKE_PRIVATE_KEY_PATH=/root/.snowflake/dbt_streamlit_apps/rsa_key.p8
    echo "##### snowflake: build #####"; "$D" build --profiles-dir . --target snowflake; echo "exit=$?"
fi
