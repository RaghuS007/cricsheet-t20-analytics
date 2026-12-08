-- Partnerships split each innings: per innings, their runs and legal balls must add up to
-- fact_innings (penalty runs awarded outside a delivery are not part of any stand), and the
-- two batters' runs can never exceed the stand's runs.
select fi.match_key, fi.innings_no, fi.delivery_runs, p.runs, fi.legal_balls, p.balls, p.bad_split
from {{ ref('fact_innings') }} fi
join (
    select match_key, innings_no, sum(runs) as runs, sum(balls) as balls,
           count(*) filter (where player1_runs + player2_runs > runs) as bad_split
    from {{ ref('mart_partnership') }}
    group by all
) p using (match_key, innings_no)
where p.runs <> fi.delivery_runs or p.balls <> fi.legal_balls or p.bad_split > 0
