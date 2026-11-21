-- Grain: one row per bowler per innings.
--   runs_conceded = runs off the bat + wides + no-balls (byes/leg-byes not charged)
--   wickets       = bowler-credited dismissals only (no run-outs / retirements)
--   maidens       = complete overs bowled entirely by this bowler with 0 runs charged
with fd as (
    select * from {{ ref('fact_delivery') }}
    {% if not var('include_super_overs') %} where not is_super_over {% endif %}
),

overs as (
    select
        fd.match_key, fd.innings_no, fd.over_number,
        any_value(fd.bowler_key)                                as bowler_key,
        count(distinct fd.bowler_key)                           as n_bowlers,
        count(*) filter (where fd.is_legal_ball)                as legal_balls,
        sum(fd.bowler_runs_conceded)                            as runs_conceded,
        any_value(fi.balls_per_over)                            as balls_per_over
    from fd
    join {{ ref('fact_innings') }} fi using (match_key, innings_no)
    group by all
),

maidens as (
    select match_key, innings_no, bowler_key, count(*) as maidens
    from overs
    where n_bowlers = 1 and legal_balls >= balls_per_over and runs_conceded = 0
    group by all
),

bowl as (
    select
        match_key, innings_no, bowler_key as player_key,
        count(*) filter (where is_legal_ball)                   as legal_balls,
        sum(bowler_runs_conceded)                               as runs_conceded,
        sum(n_bowler_wickets)                                   as wickets,
        count(*) filter (where is_bowler_dot)                   as dot_balls,
        count(*) filter (where is_four)                         as fours_conceded,
        count(*) filter (where is_six)                          as sixes_conceded,
        sum(extras_wides)                                       as wide_runs,
        sum(extras_noballs)                                     as noball_runs,
        count(*) filter (where extras_wides > 0)                as wides_bowled,
        count(*) filter (where extras_noballs > 0)              as noballs_bowled
    from fd
    group by all
)

select
    b.match_key,
    b.innings_no,
    b.player_key,
    p.player_name,
    fi.bowling_team_key,
    bt.team_name                                         as bowling_team_name,
    bt.franchise_name                                    as bowling_franchise_name,
    fi.batting_team_key,
    ot.team_name                                         as batting_team_name,
    ctx.* exclude (match_key),
    fi.balls_per_over,
    b.legal_balls,
    {{ overs_notation('b.legal_balls', 'fi.balls_per_over') }} as overs_display,
    b.runs_conceded,
    b.wickets,
    coalesce(m.maidens, 0)                               as maidens,
    b.dot_balls,
    b.fours_conceded,
    b.sixes_conceded,
    b.wide_runs,
    b.noball_runs,
    b.wides_bowled,
    b.noballs_bowled,
    {{ safe_div('b.runs_conceded', 'b.legal_balls', 'fi.balls_per_over') }} as economy,
    {{ safe_div('b.legal_balls', 'b.wickets') }}         as bowling_strike_rate,
    {{ safe_div('b.runs_conceded', 'b.wickets') }}       as bowling_average,
    b.wickets >= 3                                       as is_three_plus_wickets,
    b.wickets >= 5                                       as is_five_plus_wickets
from bowl b
left join maidens m on m.match_key = b.match_key and m.innings_no = b.innings_no and m.bowler_key = b.player_key
join {{ ref('fact_innings') }} fi on fi.match_key = b.match_key and fi.innings_no = b.innings_no
join {{ ref('mart_match_context') }} ctx on ctx.match_key = b.match_key
left join {{ ref('dim_player') }} p on p.player_key = b.player_key
left join {{ ref('dim_team') }} bt on bt.team_key = fi.bowling_team_key
left join {{ ref('dim_team') }} ot on ot.team_key = fi.batting_team_key
