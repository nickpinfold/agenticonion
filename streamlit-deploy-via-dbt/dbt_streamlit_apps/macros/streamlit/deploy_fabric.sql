{#- ====================FABRIC_DEPLOY==================== -#}
{#-
    Microsoft Fabric has no Streamlit runtime. The app runs in the browser as an
    stlite (Streamlit on WebAssembly) bundle, hosted as a Fabric App item, and a
    Fabric App cannot be created from SQL. So on Fabric the materialisation writes
    the source, manifests and settings as one deploy row and queues it.
    scripts/build_stlite_bundle.py is the deployer: it reads the QUEUED row,
    exports the marts the app reads, builds the static bundle, and the Rayfin CLI
    publishes it as a Fabric App.
-#}

{#- T-SQL has no CREATE TABLE IF NOT EXISTS. varchar(max) holds the app source
    (about 26 KB); Fabric Warehouse has no nvarchar. -#}
{% macro fabric__streamlit_create_deploy_table(deploy_table) %}
    if object_id('{{ deploy_table.schema }}.{{ deploy_table.identifier }}', 'U') is null
    create table {{ deploy_table }} (
        app_name        varchar(256),
        model_name      varchar(256),
        app_source      varchar(max),
        source_hash     varchar(64),
        target_name     varchar(256),
        stage_path      varchar(1000),
        app_title       varchar(256),
        main_file       varchar(256),
        query_warehouse varchar(256),
        app_runtime     varchar(256),
        runtime_name    varchar(256),
        compute_pool    varchar(256),
        external_access varchar(1000),
        app_files       varchar(max),
        status          varchar(32),
        message         varchar(4000),
        app_url         varchar(1000),
        deployed_at     datetime2(6)
    )
{% endmacro %}


{% macro fabric__streamlit_deploy(params, source_hash, stage_path) %}
    {%- if params['app_deploy_method'] == 'none' -%}
        {{ return({'status': 'SKIPPED', 'message': 'deploy method none', 'app_url': none}) }}
    {%- endif -%}
    {{ log("streamlit: Fabric Apps are published with the Rayfin CLI, not SQL. Row queued; run "
           ~ "`python -I scripts/build_stlite_bundle.py` to build " ~ params['app_name'] ~ " for a Fabric App.", info=True) }}
    {{ return({'status': 'QUEUED',
               'message': 'queued for scripts/build_stlite_bundle.py: a Fabric App cannot be created from SQL',
               'app_url': none}) }}
{% endmacro %}
