-- ====================DIM_DATE====================
-- One row per calendar day, with the real New Zealand public holidays marked.

select
    calendar_date,
    {{ week_start('calendar_date') }}                   as week_start,
    {{ dbt.date_trunc('month', 'calendar_date') }}      as month_start,
    day_of_week_iso,
    is_weekend,
    is_public_holiday,
    holiday_name,
    is_business_day
from {{ ref('int_calendar_days') }}
