-- Where the team IPL database covers a match, each side has exactly one captain and one keeper.
-- warn, not error: a player the name matching couldn't place shows up here, and that is a
-- review item, not a reason to block the dashboard.
{{ config(severity='warn') }}
select match_key, team_key,
       count(*) filter (where is_captain) as n_captains,
       count(*) filter (where is_keeper)  as n_keepers
from {{ ref('bridge_match_player') }}
where is_captain is not null
group by all
having count(*) filter (where is_captain) <> 1 or count(*) filter (where is_keeper) <> 1
