-- Grain: one row per innings (regulation and super over). Starts from the innings list so an
-- innings with no deliveries (e.g. abandoned before a ball, forfeited) still appears.
-- runs = sum of delivery runs + innings-level penalty runs (pre/post) that Cricsheet records
-- outside the ball-by-ball data.
with ic as (
    select * from {{ ref('int_innings_context') }}
),

agg as (
    select
        match_key,
        innings_no,
        sum(runs_total)                                            as delivery_runs,
        sum(n_dismissals)                                          as wickets,
        count(*) filter (where is_legal_ball)                      as legal_balls,
        count(*)                                                   as deliveries,
        sum(runs_extras)                                           as extras,
        sum(extras_wides)                                          as wides,
        sum(extras_noballs)                                        as noballs,
        sum(extras_byes)                                           as byes,
        sum(extras_legbyes)                                        as legbyes,
        sum(extras_penalty)                                        as penalty_extras,
        count(*) filter (where is_four)                            as fours,
        count(*) filter (where is_six)                             as sixes,
        count(*) filter (where is_dot_ball)                        as dot_balls,
        sum(runs_total) filter (where phase = 'powerplay')         as powerplay_runs,
        sum(n_dismissals) filter (where phase = 'powerplay')       as powerplay_wickets,
        count(*) filter (where phase = 'powerplay' and is_legal_ball) as powerplay_balls,
        sum(runs_total) filter (where phase = 'middle')            as middle_runs,
        sum(n_dismissals) filter (where phase = 'middle')          as middle_wickets,
        count(*) filter (where phase = 'middle' and is_legal_ball) as middle_balls,
        sum(runs_total) filter (where phase = 'death')             as death_runs,
        sum(n_dismissals) filter (where phase = 'death')           as death_wickets,
        count(*) filter (where phase = 'death' and is_legal_ball)  as death_balls
    from {{ ref('fact_delivery') }}
    group by all
)

select
    {{ skey(['ic.match_id', 'ic.innings_no']) }}                     as innings_key,
    ic.match_id                                                      as match_key,
    ic.innings_no,
    ic.innings_seq,
    ic.is_super_over,
    ic.gender,
    dm.date_key,
    dm.season_key,
    dm.competition_key,
    dm.venue_key,
    ic.batting_team_key,
    ic.bowling_team_key,
    ic.balls_per_over,
    ic.allotted_overs,
    ic.powerplay_last_over,
    ic.death_first_over,
    ic.target_runs,
    ic.target_overs,
    ic.penalty_runs_pre,
    ic.penalty_runs_post,
    coalesce(a.delivery_runs, 0)                                     as delivery_runs,
    coalesce(a.delivery_runs, 0) + ic.penalty_runs_pre + ic.penalty_runs_post as runs,
    coalesce(a.wickets, 0)                                           as wickets,
    coalesce(a.legal_balls, 0)                                       as legal_balls,
    {{ overs_notation('coalesce(a.legal_balls, 0)', 'ic.balls_per_over') }} as overs_display,
    coalesce(a.deliveries, 0)                                        as deliveries,
    coalesce(a.extras, 0)                                            as extras,
    coalesce(a.wides, 0)                                             as wides,
    coalesce(a.noballs, 0)                                           as noballs,
    coalesce(a.byes, 0)                                              as byes,
    coalesce(a.legbyes, 0)                                           as legbyes,
    coalesce(a.penalty_extras, 0)                                    as penalty_extras,
    coalesce(a.fours, 0)                                             as fours,
    coalesce(a.sixes, 0)                                             as sixes,
    coalesce(a.dot_balls, 0)                                         as dot_balls,
    coalesce(a.powerplay_runs, 0)    as powerplay_runs,
    coalesce(a.powerplay_wickets, 0) as powerplay_wickets,
    coalesce(a.powerplay_balls, 0)   as powerplay_balls,
    coalesce(a.middle_runs, 0)       as middle_runs,
    coalesce(a.middle_wickets, 0)    as middle_wickets,
    coalesce(a.middle_balls, 0)      as middle_balls,
    coalesce(a.death_runs, 0)        as death_runs,
    coalesce(a.death_wickets, 0)     as death_wickets,
    coalesce(a.death_balls, 0)       as death_balls,
    {{ safe_div('coalesce(a.delivery_runs, 0) + ic.penalty_runs_pre + ic.penalty_runs_post',
                'coalesce(a.legal_balls, 0)', 'ic.balls_per_over') }}   as run_rate,
    coalesce(a.wickets, 0) >= 10                                     as is_all_out,
    ic.has_miscounted_overs,
    ic.absent_hurt_names
from ic
join {{ ref('dim_match') }} dm on dm.match_key = ic.match_id
left join agg a on a.match_key = ic.match_id and a.innings_no = ic.innings_no
