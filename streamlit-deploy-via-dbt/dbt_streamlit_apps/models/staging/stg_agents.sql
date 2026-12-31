-- ====================STG_AGENTS====================
-- Synthetic support agents. left_on is empty for current staff.

select
    agent_id,
    trim(agent_name)                                    as agent_name,
    trim(team)                                          as team,
    cast(started_on as date)                            as started_on,
    cast(nullif(trim(left_on), '') as date)             as left_on
from {{ ref('raw_agents') }}
