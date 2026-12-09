-- Grain: innings x phase x dots in a row the batter had just faced (0-5, 5 = 5 or more).
-- League-level check of "dots build pressure that brings wickets": out % and boundary % on the
-- next ball, by the run of dots before it. Additive counts.
select
    match_key, innings_no, phase,
    least(streak, 5)                    as dots_before,
    count(*)                            as balls,
    count(*) filter (where is_out)      as outs,
    count(*) filter (where is_boundary) as boundaries,
    sum(runs_batter)                    as runs
from {{ ref('int_faced_streak') }}
group by all
