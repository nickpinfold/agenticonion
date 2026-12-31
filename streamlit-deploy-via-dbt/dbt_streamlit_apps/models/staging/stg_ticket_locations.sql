-- ====================STG_TICKET_LOCATIONS====================
-- One row per ticket: the Wellington site it was raised from (synthetic), with
-- H3 cells at resolutions 8 to 12 pre-computed upstream by h3-py, so no adapter
-- needs an H3 function.

select
    ticket_id,
    trim(suburb)                                        as suburb,
    cast(latitude as {{ type_double() }})               as latitude,
    cast(longitude as {{ type_double() }})              as longitude,
    lower(trim(h3_res_8))                               as h3_res_8,
    lower(trim(h3_res_9))                               as h3_res_9,
    lower(trim(h3_res_10))                              as h3_res_10,
    lower(trim(h3_res_11))                              as h3_res_11,
    lower(trim(h3_res_12))                              as h3_res_12
from {{ ref('raw_ticket_locations') }}
