-- Grain: one row per on-field umpire per match (Cricsheet info.officials.umpires).
-- umpire_key = the registry id, else the name as written.
select distinct
    match_id                                    as match_key,
    coalesce(official_id, official_name)        as umpire_key,
    official_name                               as umpire_name
from {{ ref('stg_cricsheet__officials') }}
where official_role = 'umpires'
