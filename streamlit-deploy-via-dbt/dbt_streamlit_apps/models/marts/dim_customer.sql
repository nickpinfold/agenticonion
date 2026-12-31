-- ====================DIM_CUSTOMER====================
-- One row per customer of the fictional Kōwhai Cloud.

select
    customer_id,
    customer_name,
    segment,
    region,
    customer_since
from {{ ref('stg_customers') }}
