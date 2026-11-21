-- Runs reconciliation across layers: each innings total in fact_innings must equal the sum of
-- its staged deliveries plus the innings-level penalty runs Cricsheet records separately.
with stg as (
    select match_id, innings_no, sum(runs_total) as runs
    from {{ ref('stg_cricsheet__deliveries') }}
    group by all
)

select fi.match_key, fi.innings_no, fi.runs as fact_runs,
       coalesce(stg.runs, 0) + fi.penalty_runs_pre + fi.penalty_runs_post as expected_runs
from {{ ref('fact_innings') }} fi
left join stg on stg.match_id = fi.match_key and stg.innings_no = fi.innings_no
where fi.runs <> coalesce(stg.runs, 0) + fi.penalty_runs_pre + fi.penalty_runs_post
