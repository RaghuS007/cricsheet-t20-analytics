-- Mart vs fact reconciliation for bowling: wickets and runs conceded must match fact_delivery.
select m.wickets, f.wickets as fact_wickets, m.runs, f.runs as fact_runs
from (select sum(wickets) as wickets, sum(runs_conceded) as runs from {{ ref('mart_bowling_innings') }}) m,
     (select sum(n_bowler_wickets) as wickets, sum(bowler_runs_conceded) as runs
      from {{ ref('fact_delivery') }} where not is_super_over) f
where m.wickets <> f.wickets or m.runs <> f.runs
