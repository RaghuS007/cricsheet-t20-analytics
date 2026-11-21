-- Grain: bowler x innings x phase. Additive counts; compute economy etc. after filtering.
with agg as (
    select
        fd.match_key,
        fd.innings_no,
        fd.bowler_key                                       as player_key,
        fd.phase,
        any_value(fd.bowling_team_key)                      as bowling_team_key,
        any_value(fd.batting_team_key)                      as batting_team_key,
        count(*) filter (where fd.is_legal_ball)            as legal_balls,
        sum(fd.bowler_runs_conceded)                        as runs_conceded,
        sum(fd.n_bowler_wickets)                            as wickets,
        count(*) filter (where fd.is_bowler_dot)            as dot_balls,
        count(*) filter (where fd.is_four)                  as fours_conceded,
        count(*) filter (where fd.is_six)                   as sixes_conceded,
        count(*) filter (where fd.extras_wides > 0)         as wides_bowled,
        count(*) filter (where fd.extras_noballs > 0)       as noballs_bowled
    from {{ ref('fact_delivery') }} fd
    where not fd.is_super_over
    group by fd.match_key, fd.innings_no, fd.bowler_key, fd.phase
)

select
    a.match_key,
    a.innings_no,
    a.player_key,
    p.player_name,
    a.phase,
    a.bowling_team_key,
    bt.franchise_name                                       as bowling_franchise_name,
    a.batting_team_key,
    ctx.* exclude (match_key),
    fi.balls_per_over,
    a.legal_balls,
    a.runs_conceded,
    a.wickets,
    a.dot_balls,
    a.fours_conceded,
    a.sixes_conceded,
    a.wides_bowled,
    a.noballs_bowled
from agg a
join {{ ref('fact_innings') }} fi on fi.match_key = a.match_key and fi.innings_no = a.innings_no
join {{ ref('mart_match_context') }} ctx on ctx.match_key = a.match_key
left join {{ ref('dim_player') }} p on p.player_key = a.player_key
left join {{ ref('dim_team') }} bt on bt.team_key = a.bowling_team_key
