-- ====================STG_CUSTOMERS====================
-- Synthetic customers. Source quirk handled: names can carry stray spaces.

select
    customer_id,
    trim(customer_name)                     as customer_name,
    trim(segment)                           as segment,
    trim(region)                            as region,
    cast(customer_since as date)            as customer_since
from {{ ref('raw_customers') }}
