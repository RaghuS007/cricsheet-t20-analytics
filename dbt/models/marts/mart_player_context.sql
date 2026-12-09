-- Grain: player x innings x phase x role (batting / bowling). Actual output next to what an
-- average player would have produced from the same balls in the same context, where context =
-- gender x format x competition x season x phase. The context rates come from these same rows,
-- so in every context runs = exp_runs and outs = exp_outs exactly (dbt test).
--   batting: balls = balls faced; runs = off the bat; outs = dismissals (run-outs included)
--   bowling: balls = legal balls; runs = charged to the bowler (wides, no-balls); outs = bowler wickets
-- Not adjusted for venue, opposition or match situation.
with bat as (
    select match_key, innings_no, player_key, player_name, phase, 'batting' as role,
           batting_franchise_name as franchise_name,
           gender, match_format, competition_key, competition_short_name, season_key, season_start_year,
           venue_key, team_type, balls_faced as balls, runs, dismissals as outs
    from {{ ref('mart_batting_phase') }}
),

bowl as (
    select match_key, innings_no, player_key, player_name, phase, 'bowling' as role,
           bowling_franchise_name as franchise_name,
           gender, match_format, competition_key, competition_short_name, season_key, season_start_year,
           venue_key, team_type, legal_balls as balls, runs_conceded as runs, wickets as outs
    from {{ ref('mart_bowling_phase') }}
),

r as (select * from bat union all select * from bowl)

select
    r.*,
    r.balls * sum(r.runs) over c / nullif(sum(r.balls) over c, 0) as exp_runs,
    r.balls * sum(r.outs) over c / nullif(sum(r.balls) over c, 0) as exp_outs
from r
window c as (partition by r.role, r.gender, r.match_format, r.competition_key, r.season_key, r.phase)
