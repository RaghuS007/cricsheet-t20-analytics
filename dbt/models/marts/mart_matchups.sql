-- Batter vs bowler head-to-head.
-- Grain: batter x bowler x season x competition x phase (super overs excluded).
-- dismissals = the batter dismissed by this bowler with bowler credit (not run-outs).
with fd as (
    select * from {{ ref('fact_delivery') }} where not is_super_over
),

bowler_dismissals as (
    select delivery_key, player_out_key, count(*) as n
    from {{ ref('fact_wicket') }}
    where is_bowler_wicket
    group by all
)

select
    fd.batter_key,
    bp.player_name                                           as batter_name,
    fd.bowler_key,
    wp.player_name                                           as bowler_name,
    fd.gender,
    fd.match_format,
    fd.season_key,
    fd.competition_key,
    any_value(dc.competition_short_name)                     as competition_short_name,
    any_value(dc.competition_type)                           as team_type,
    any_value(ds.season_start_year)                          as season_start_year,
    fd.phase,
    count(distinct fd.match_key)                             as matches,
    count(*) filter (where fd.is_ball_faced)                 as balls_faced,
    sum(fd.runs_batter)                                      as runs,
    count(*) filter (where fd.is_batter_dot)                 as dot_balls,
    count(*) filter (where fd.is_four)                       as fours,
    count(*) filter (where fd.is_six)                        as sixes,
    coalesce(sum(bd.n), 0)                                   as dismissals
from fd
left join bowler_dismissals bd
    on bd.delivery_key = fd.delivery_key and bd.player_out_key = fd.batter_key
left join {{ ref('dim_player') }} bp on bp.player_key = fd.batter_key
left join {{ ref('dim_player') }} wp on wp.player_key = fd.bowler_key
left join {{ ref('dim_competition') }} dc on dc.competition_key = fd.competition_key
left join {{ ref('dim_season') }} ds on ds.season_key = fd.season_key
group by fd.batter_key, bp.player_name, fd.bowler_key, wp.player_name,
         fd.gender, fd.match_format, fd.season_key, fd.competition_key, fd.phase
