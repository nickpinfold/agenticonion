-- Every synthetic ticket location lies inside the Wellington City bounding box.
select ticket_id, latitude, longitude
from {{ ref('stg_ticket_locations') }}
where latitude not between -41.36 and -41.14
   or longitude not between 174.70 and 174.86
