-- Grain: player x innings x phase x role (batting / bowling). Actual output next to what an
-- average player would have produced from the same balls (int_player_context).
--   batting: balls = balls faced; runs = off the bat; outs = dismissals (run-outs included)
--   bowling: balls = legal balls; runs = charged to the bowler (wides, no-balls); outs = bowler wickets
--
-- exp_runs / exp_outs: the context average (gender x format x competition x season x phase).
-- exp_runs_opp / exp_outs_opp: also adjusted for the opposition, using mart_opponent_strength
--   (e.g. facing an attack that concedes 20% more than par raises a batter's expected runs by
--   20%), then rescaled within each context so it still sums to the actual totals there.
-- In every context, actual = expected in total, with and without the adjustment (dbt test).
-- Not adjusted for venue or match situation.
with raw as (
    select
        i.*,
        coalesce(s.opp_runs_factor, 1) as opp_runs_factor,
        coalesce(s.opp_outs_factor, 1) as opp_outs_factor,
        i.exp_runs * coalesce(s.opp_runs_factor, 1) as er,
        i.exp_outs * coalesce(s.opp_outs_factor, 1) as eo
    from {{ ref('int_player_context') }} i
    left join {{ ref('mart_opponent_strength') }} s
        on s.role = i.role and s.gender = i.gender and s.match_format = i.match_format
       and s.season_start_year = i.season_start_year and s.opp_team_key = i.opp_team_key
)

select
    raw.* exclude (er, eo),
    er * sum(runs) over c / nullif(sum(er) over c, 0) as exp_runs_opp,
    eo * sum(outs) over c / nullif(sum(eo) over c, 0) as exp_outs_opp
from raw
window c as (partition by role, gender, match_format, competition_key, season_key, phase)
