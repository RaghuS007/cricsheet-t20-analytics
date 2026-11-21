-- Grain: batter x innings x phase. Additive counts only; ratios (SR, dot %, boundary %)
-- are computed AFTER filtering in the dashboard, because ratios cannot be summed.
with fd as (
    select * from {{ ref('fact_delivery') }} where not is_super_over
),

bat as (
    select
        match_key, innings_no, batter_key as player_key, phase,
        any_value(batting_team_key)              as batting_team_key,
        any_value(bowling_team_key)              as bowling_team_key,
        sum(runs_batter)                         as runs,
        count(*) filter (where is_ball_faced)    as balls_faced,
        count(*) filter (where is_four)          as fours,
        count(*) filter (where is_six)           as sixes,
        count(*) filter (where is_batter_dot)    as dot_balls
    from fd
    group by match_key, innings_no, batter_key, phase
),

outs as (
    select match_key, innings_no, player_out_key as player_key, phase, count(*) as dismissals
    from {{ ref('fact_wicket') }}
    where is_batter_dismissal and not is_super_over
    group by all
)

select
    b.match_key,
    b.innings_no,
    b.player_key,
    p.player_name,
    b.phase,
    b.batting_team_key,
    bt.franchise_name        as batting_franchise_name,
    b.bowling_team_key,
    ctx.* exclude (match_key),
    b.runs,
    b.balls_faced,
    b.fours,
    b.sixes,
    b.dot_balls,
    coalesce(o.dismissals, 0) as dismissals
from bat b
left join outs o using (match_key, innings_no, player_key, phase)
join {{ ref('mart_match_context') }} ctx using (match_key)
left join {{ ref('dim_player') }} p on p.player_key = b.player_key
left join {{ ref('dim_team') }} bt on bt.team_key = b.batting_team_key
