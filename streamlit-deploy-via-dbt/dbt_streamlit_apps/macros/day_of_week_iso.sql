{#- ====================DAY_OF_WEEK_ISO==================== -#}
{#- ISO day of the week, Monday = 1 to Sunday = 7, on every adapter. dbt ships
    no cross-database date_part macro, and the non-ISO functions disagree on
    which day is 0. -#}

{% macro day_of_week_iso(date_expr) %}
    {{ return(adapter.dispatch('day_of_week_iso', 'dbt_streamlit_apps')(date_expr)) }}
{% endmacro %}

{% macro default__day_of_week_iso(date_expr) -%}
    extract(isodow from {{ date_expr }})
{%- endmacro %}

{% macro databricks__day_of_week_iso(date_expr) -%}
    extract(dayofweek_iso from {{ date_expr }})
{%- endmacro %}

{% macro snowflake__day_of_week_iso(date_expr) -%}
    dayofweekiso({{ date_expr }})
{%- endmacro %}

{#- BigQuery's dayofweek is Sunday = 1 to Saturday = 7; shift it to ISO. -#}
{% macro bigquery__day_of_week_iso(date_expr) -%}
    mod(extract(dayofweek from {{ date_expr }}) + 5, 7) + 1
{%- endmacro %}

{#- T-SQL: 1900-01-01 was a Monday, so days since then, modulo 7, plus 1 is the ISO
    day. Independent of the session's DATEFIRST setting. -#}
{% macro fabric__day_of_week_iso(date_expr) -%}
    ((datediff(day, cast('19000101' as date), {{ date_expr }}) % 7) + 1)
{%- endmacro %}
