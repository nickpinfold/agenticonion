{#- ====================TYPE_TS==================== -#}
{#- A timestamp without time zone. In T-SQL `timestamp` is rowversion, not a
    date and time, so Fabric uses datetime2(6), its finest precision. -#}
{% macro type_ts() %}
    {{ return(adapter.dispatch('type_ts', 'dbt_streamlit_apps')()) }}
{% endmacro %}
{% macro default__type_ts() -%}
    timestamp
{%- endmacro %}
{% macro fabric__type_ts() -%}
    datetime2(6)
{%- endmacro %}
