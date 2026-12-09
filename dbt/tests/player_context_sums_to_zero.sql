-- Expected values are scaled to the context's own totals, so in every context the sum of
-- (actual - expected) must be zero for runs and outs, with and without the opposition
-- adjustment. Contexts where no ball was faced or bowled have no rate and are skipped.
select role, gender, match_format, competition_key, season_key, phase,
       sum(runs) - sum(exp_runs) as runs_gap, sum(outs) - sum(exp_outs) as outs_gap,
       sum(runs) - sum(exp_runs_opp) as runs_gap_opp, sum(outs) - sum(exp_outs_opp) as outs_gap_opp
from {{ ref('mart_player_context') }}
group by all
having sum(balls) > 0
   and (abs(sum(runs) - sum(exp_runs)) > 1e-4 or abs(sum(outs) - sum(exp_outs)) > 1e-4
        or abs(sum(runs) - sum(exp_runs_opp)) > 1e-4
        or (sum(outs) > 0 and abs(sum(outs) - sum(exp_outs_opp)) > 1e-4))
