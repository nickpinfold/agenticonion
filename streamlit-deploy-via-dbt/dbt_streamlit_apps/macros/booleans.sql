{#- ====================BOOLEANS==================== -#}
{#- T-SQL (Fabric Warehouse) has no boolean type: a comparison cannot be a column,
    a bit column cannot stand alone as a predicate, and there are no true/false
    literals. These four macros keep one model for every engine. Each default
    branch compiles to exactly the SQL the other engines ran before. -#}

{#- A predicate as a column value: true, false, or null when it is unknown. -#}
{% macro bool_expr(predicate) %}
    {{ return(adapter.dispatch('bool_expr', 'dbt_streamlit_apps')(predicate)) }}
{% endmacro %}
{% macro default__bool_expr(predicate) -%}
    {{ predicate }}
{%- endmacro %}
{% macro fabric__bool_expr(predicate) -%}
    cast(case when {{ predicate }} then 1 when not ({{ predicate }}) then 0 end as bit)
{%- endmacro %}

{#- A boolean column used as a predicate (where, join, case when). -#}
{% macro is_true(column) %}
    {{ return(adapter.dispatch('is_true', 'dbt_streamlit_apps')(column)) }}
{% endmacro %}
{% macro default__is_true(column) -%}
    {{ column }}
{%- endmacro %}
{% macro fabric__is_true(column) -%}
    {{ column }} = 1
{%- endmacro %}

{#- A boolean column that is false (not null, not true). -#}
{% macro is_false(column) %}
    {{ return(adapter.dispatch('is_false', 'dbt_streamlit_apps')(column)) }}
{% endmacro %}
{% macro default__is_false(column) -%}
    {{ column }} = false
{%- endmacro %}
{% macro fabric__is_false(column) -%}
    {{ column }} = 0
{%- endmacro %}

{#- A boolean literal. -#}
{% macro bool_literal(value) %}
    {{ return(adapter.dispatch('bool_literal', 'dbt_streamlit_apps')(value)) }}
{% endmacro %}
{% macro default__bool_literal(value) -%}
    {{ 'true' if value else 'false' }}
{%- endmacro %}
{% macro fabric__bool_literal(value) -%}
    cast({{ 1 if value else 0 }} as bit)
{%- endmacro %}
