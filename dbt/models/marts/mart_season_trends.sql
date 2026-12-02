-- Grain: competition x season x gender x phase (super overs excluded).
-- Powers the Season Trends page: run rate, boundary %, dot %, wickets per over over time.
select
    ctx.competition_key,
    ctx.competition_name,
    ctx.competition_short_name,
    ctx.competition_type,
    ctx.season_key,
    ctx.season_start_year,
    ctx.gender,
    ctx.match_format,
    fd.phase,
    count(distinct fd.match_key)                     as matches,
    sum(fd.runs_total)                               as runs,
    count(*) filter (where fd.is_legal_ball)         as legal_balls,
    sum(fd.n_dismissals)                             as wickets,
    count(*) filter (where fd.is_four)               as fours,
    count(*) filter (where fd.is_six)                as sixes,
    count(*) filter (where fd.is_dot_ball)           as dot_balls,
    sum(fd.runs_extras)                              as extras,
    any_value(fi.balls_per_over)                     as balls_per_over
from {{ ref('fact_delivery') }} fd
join {{ ref('fact_innings') }} fi using (match_key, innings_no)
join {{ ref('mart_match_context') }} ctx on ctx.match_key = fd.match_key
where not fd.is_super_over
group by all
