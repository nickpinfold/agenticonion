-- ====================INT_CALENDAR_DAYS====================
-- One row per day, with the business-hours window for that day. A business day
-- is a weekday that is not a New Zealand public holiday.

with spine as (
    {{ calendar_spine(
        start_date="cast('" ~ var('calendar_start') ~ "' as date)",
        end_date="cast('" ~ var('calendar_end') ~ "' as date)"
    ) }}
),

days as (
    select cast(date_day as date) as calendar_date
    from spine
)

select
    d.calendar_date,
    {{ day_of_week_iso('d.calendar_date') }}                                 as day_of_week_iso,
    {{ bool_expr(day_of_week_iso('d.calendar_date') ~ ' in (6, 7)') }}      as is_weekend,
    h.holiday_name,
    {{ bool_expr('h.holiday_date is not null') }}                          as is_public_holiday,
    {{ bool_expr(day_of_week_iso('d.calendar_date') ~ ' not in (6, 7) and h.holiday_date is null') }}
                                                                           as is_business_day,
    -- cast back to timestamp: on BigQuery dbt.dateadd returns a DATETIME, which
    -- cannot be compared with the TIMESTAMP status intervals.
    cast({{ dbt.dateadd('hour', var('business_open_hour'), 'cast(d.calendar_date as ' ~ type_ts() ~ ')') }} as {{ type_ts() }})  as business_open_at,
    cast({{ dbt.dateadd('hour', var('business_close_hour'), 'cast(d.calendar_date as ' ~ type_ts() ~ ')') }} as {{ type_ts() }}) as business_close_at
from days as d
left join {{ ref('stg_public_holidays') }} as h
    on h.holiday_date = d.calendar_date
