-- ====================STG_CSAT_RESPONSES====================
-- One satisfaction survey answer per ticket, score 1 (poor) to 5 (great).

select
    ticket_id,
    cast(responded_at as {{ type_ts() }})                     as responded_at,
    cast(score as integer)                              as csat_score
from {{ ref('raw_csat_responses') }}
