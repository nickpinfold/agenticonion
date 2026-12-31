{#- ====================BIGQUERY_DEPLOY==================== -#}
{#-
    Google Cloud has no Streamlit-in-the-warehouse. The app runs as a private
    Cloud Run service reading BigQuery, and Cloud Run cannot be created from SQL.
    So on BigQuery the materialisation writes the source, manifests and settings
    as one deploy row and queues it. scripts/deploy_cloud_run_app.py is the
    deployer: it reads QUEUED rows, builds the container folder from the stored
    source, runs `gcloud run deploy`, and marks the row DEPLOYED with the URL.
-#}

{% macro bigquery__streamlit_create_deploy_table(deploy_table) %}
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
    options (description = 'One row per Streamlit app per dbt target. Written by the dbt streamlit materialisation; read by scripts/deploy_cloud_run_app.py.')
{% endmacro %}


{% macro bigquery__streamlit_deploy(params, source_hash, stage_path) %}
    {%- if params['app_deploy_method'] == 'none' -%}
        {{ return({'status': 'SKIPPED', 'message': 'deploy method none', 'app_url': none}) }}
    {%- endif -%}
    {{ log("streamlit: Cloud Run services are created through gcloud, not SQL. Row queued; run "
           ~ "`python -I scripts/deploy_cloud_run_app.py` to deploy " ~ params['app_name'] ~ ".", info=True) }}
    {{ return({'status': 'QUEUED',
               'message': 'queued for scripts/deploy_cloud_run_app.py: Cloud Run cannot be created from SQL',
               'app_url': none}) }}
{% endmacro %}
