{#- ====================DATABRICKS_DEPLOY==================== -#}
{#-
    A Databricks App cannot be created from SQL: Apps are a workspace API, not a
    Unity Catalog object. So on Databricks the materialisation does everything it
    can in SQL (writes the source, manifests and settings as one deploy row) and
    queues it. scripts/deploy_databricks_app.py is the deployer: it reads QUEUED
    rows, uploads the files, creates or updates the App, grants its service
    principal read access to the marts, and marks the row DEPLOYED with the URL.
-#}

{% macro databricks__streamlit_create_deploy_table(deploy_table) %}
    create table if not exists {{ deploy_table }} (
        app_name        string,
        model_name      string,
        app_source      string,
        source_hash     string,
        target_name     string,
        stage_path      string,
        app_title       string,
        main_file       string,
        query_warehouse string,
        app_runtime     string,
        runtime_name    string,
        compute_pool    string,
        external_access string,
        app_files       string,
        status          string,
        message         string,
        app_url         string,
        deployed_at     timestamp
    )
    comment 'One row per Streamlit app per dbt target. Written by the dbt streamlit materialisation; read by scripts/deploy_databricks_app.py.'
{% endmacro %}


{% macro databricks__streamlit_deploy(params, source_hash, stage_path) %}
    {%- if params['app_deploy_method'] == 'none' -%}
        {{ return({'status': 'SKIPPED', 'message': 'deploy method none', 'app_url': none}) }}
    {%- endif -%}
    {{ log("streamlit: Databricks Apps are created through the workspace API, not SQL. Row queued; run "
           ~ "`python -I scripts/deploy_databricks_app.py` to deploy " ~ params['app_name'] ~ ".", info=True) }}
    {{ return({'status': 'QUEUED',
               'message': 'queued for scripts/deploy_databricks_app.py: Databricks Apps cannot be created from SQL',
               'app_url': none}) }}
{% endmacro %}
