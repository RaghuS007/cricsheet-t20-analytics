-- Grain: venue x season x competition x gender. Additive counts for venue profiling:
-- par scores (sum/count of first-innings runs), bat-first vs chase wins, toss behaviour,
-- and run/ball totals by phase.
with fm as (select * from {{ ref('fact_match') }}),

inn as (
    select
        match_key,
        sum(runs) filter (where innings_seq = 1)            as inn1_runs,
        sum(runs) filter (where innings_seq = 2)            as inn2_runs,
        sum(powerplay_runs) as powerplay_runs, sum(powerplay_balls) as powerplay_balls,
        sum(powerplay_wickets) as powerplay_wickets,
        sum(middle_runs) as middle_runs, sum(middle_balls) as middle_balls,
        sum(middle_wickets) as middle_wickets,
        sum(death_runs) as death_runs, sum(death_balls) as death_balls,
        sum(death_wickets) as death_wickets,
        sum(fours) as fours, sum(sixes) as sixes,
        sum(runs) as runs, sum(legal_balls) as legal_balls, sum(wickets) as wickets
    from {{ ref('fact_innings') }}
    where not is_super_over
    group by match_key
)

select
    ctx.venue_key,
    ctx.venue_name,
    ctx.venue_city,
    ctx.season_key,
    ctx.season_start_year,
    ctx.competition_key,
    ctx.competition_short_name,
    ctx.gender,
    ctx.match_format,
    count(*)                                                        as matches,
    count(*) filter (where fm.result_type = 'win')                  as decided_matches,
    count(*) filter (where fm.batting_first_won)                    as bat_first_wins,
    count(*) filter (where fm.batting_first_won = false)            as chase_wins,
    count(*) filter (where fm.toss_decision = 'bat')                as toss_chose_bat,
    count(*) filter (where fm.toss_decision = 'field')              as toss_chose_field,
    count(*) filter (where fm.toss_winner_won)                      as toss_winner_won,
    count(*) filter (where i.inn1_runs is not null)                 as first_innings_count,
    sum(i.inn1_runs)                                                as first_innings_runs,
    count(*) filter (where i.inn2_runs is not null)                 as second_innings_count,
    sum(i.inn2_runs)                                                as second_innings_runs,
    sum(i.runs) as runs, sum(i.legal_balls) as legal_balls, sum(i.wickets) as wickets,
    sum(i.fours) as fours, sum(i.sixes) as sixes,
    sum(i.powerplay_runs) as powerplay_runs, sum(i.powerplay_balls) as powerplay_balls,
    sum(i.powerplay_wickets) as powerplay_wickets,
    sum(i.middle_runs) as middle_runs, sum(i.middle_balls) as middle_balls,
    sum(i.middle_wickets) as middle_wickets,
    sum(i.death_runs) as death_runs, sum(i.death_balls) as death_balls,
    sum(i.death_wickets) as death_wickets
from fm
join {{ ref('mart_match_context') }} ctx using (match_key)
left join inn i using (match_key)
group by all
