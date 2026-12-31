{#- ====================TYPE_DOUBLE==================== -#}
{#- A 64-bit float on every adapter. dbt.type_float() is a 32-bit FLOAT on some
    adapters, too coarse for coordinates (about 1 m at 174 degrees east). -#}

{% macro type_double() %}
    {{ return(adapter.dispatch('type_double', 'dbt_streamlit_apps')()) }}
{% endmacro %}

{% macro default__type_double() -%}
    double
{%- endmacro %}

{% macro bigquery__type_double() -%}
    float64
{%- endmacro %}

{#- T-SQL float is float(53), 64-bit. -#}
{% macro fabric__type_double() -%}
    float
{%- endmacro %}
