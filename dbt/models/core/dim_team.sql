-- One row per team name per gender. Renamed franchises share franchise_key/franchise_name,
-- so "Delhi Daredevils" and "Delhi Capitals" can be analysed separately or together.
select
    team_key,
    team_name,
    gender,
    team_type,
    franchise_key,
    franchise_name,
    team_name <> franchise_name as is_historical_name,
    first_match_date,
    last_match_date,
    n_matches
from {{ ref('int_teams') }}
