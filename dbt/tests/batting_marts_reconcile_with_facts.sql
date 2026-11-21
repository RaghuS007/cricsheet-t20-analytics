-- Mart vs fact reconciliation: total runs off the bat in mart_batting_innings must equal the
-- same total in fact_delivery (super overs excluded on both sides).
select m.runs as mart_runs, f.runs as fact_runs
from (select sum(runs) as runs from {{ ref('mart_batting_innings') }}) m,
     (select sum(runs_batter) as runs from {{ ref('fact_delivery') }} where not is_super_over) f
where m.runs <> f.runs
