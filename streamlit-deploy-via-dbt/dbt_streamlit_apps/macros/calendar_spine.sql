{#- ====================CALENDAR_SPINE==================== -#}
{#- One row per day, date_day, from start_date up to but not including end_date.
    dbt-fabric's date_spine opens with its own WITH, and T-SQL cannot nest a WITH
    inside a CTE or a subquery, so Fabric gets a flat numbers subquery instead
    (10,000 days, about 27 years). Every other adapter keeps dbt.date_spine. -#}
{% macro calendar_spine(start_date, end_date) %}
    {{ return(adapter.dispatch('calendar_spine', 'dbt_streamlit_apps')(start_date, end_date)) }}
{% endmacro %}

{% macro default__calendar_spine(start_date, end_date) -%}
    {{ dbt.date_spine(datepart="day", start_date=start_date, end_date=end_date) }}
{%- endmacro %}

{% macro fabric__calendar_spine(start_date, end_date) -%}
    select dateadd(day, n, {{ start_date }}) as date_day
    from (
        select a.d + 10 * b.d + 100 * c.d + 1000 * e.d as n
        from (values (0), (1), (2), (3), (4), (5), (6), (7), (8), (9)) as a(d)
        cross join (values (0), (1), (2), (3), (4), (5), (6), (7), (8), (9)) as b(d)
        cross join (values (0), (1), (2), (3), (4), (5), (6), (7), (8), (9)) as c(d)
        cross join (values (0), (1), (2), (3), (4), (5), (6), (7), (8), (9)) as e(d)
    ) as numbers
    where dateadd(day, n, {{ start_date }}) < {{ end_date }}
{%- endmacro %}
