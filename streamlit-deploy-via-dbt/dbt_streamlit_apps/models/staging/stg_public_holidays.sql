-- ====================STG_PUBLIC_HOLIDAYS====================
-- Real New Zealand national public holidays (observed dates). One row per day.

select
    cast(holiday_date as date)              as holiday_date,
    trim(holiday_name)                      as holiday_name,
    {{ bool_expr("upper(trim(is_mondayised)) = 'Y'") }} as is_mondayised
from {{ ref('raw_public_holidays') }}
