-- Per-innings context needed to classify each delivery: teams, allotted overs, phase boundaries.
--
-- Phase rules (seeds/phase_rules.csv, by balls_per_over x scheduled_overs):
--   powerplay : 1 .. powerplay_last_over. Taken from Cricsheet's own *mandatory* powerplay
--               when recorded (this already reflects rain reductions), else the seed rule.
--   death     : the last `death_overs` of the overs allotted to the innings.
--   middle    : everything in between. Super-over innings get phase 'super_over'.
--   Multi-day matches (Tests, first-class) have no scheduled overs and get phase 'none'.
-- Allotted overs = target.overs for chasing innings (DLS-revised), else the scheduled overs.
-- Known limitation: a rain-shortened FIRST innings has no allotted-overs field in Cricsheet,
-- so its death phase uses the scheduled overs.
with i as (
    select * from {{ ref('stg_cricsheet__innings') }}
),

m as (
    select match_id, team1_name, team2_name, gender, balls_per_over, scheduled_overs
    from {{ ref('stg_cricsheet__matches') }}
),

pp as (
    select match_id, innings_no, max(to_over_number) as pp_last_over
    from {{ ref('stg_cricsheet__powerplays') }}
    where powerplay_type = 'mandatory'
      and from_over_number = 1   -- ODIs also record overs 11-40 and 41-50 as 'mandatory' (PP2/PP3)
    group by all
),

base as (
    select
        i.match_id,
        i.innings_no,
        i.is_super_over,
        row_number() over (partition by i.match_id, i.is_super_over order by i.innings_no) as innings_seq,
        i.batting_team_name,
        case when i.batting_team_name = m.team1_name then m.team2_name else m.team1_name end as bowling_team_name,
        m.gender,
        m.balls_per_over,
        m.scheduled_overs,
        i.target_runs,
        i.target_overs,
        coalesce(i.target_overs, m.scheduled_overs)::double                            as allotted_overs,
        coalesce(r.powerplay_overs, cast(round(0.3 * m.scheduled_overs) as integer))  as rule_powerplay_overs,
        coalesce(r.death_overs, cast(round(0.25 * m.scheduled_overs) as integer))     as rule_death_overs,
        pp.pp_last_over,
        i.penalty_runs_pre,
        i.penalty_runs_post,
        i.has_miscounted_overs,
        i.absent_hurt_names
    from i
    join m using (match_id)
    left join pp using (match_id, innings_no)
    left join {{ ref('phase_rules') }} r
        on r.balls_per_over = m.balls_per_over
       and r.scheduled_overs = m.scheduled_overs
)

select
    *,
    {{ team_key('batting_team_name', 'gender') }}  as batting_team_key,
    {{ team_key('bowling_team_name', 'gender') }}  as bowling_team_key,
    coalesce(pp_last_over, least(rule_powerplay_overs, cast(ceil(allotted_overs) as integer)))
                                                   as powerplay_last_over,
    greatest(
        cast(ceil(allotted_overs) as integer) - rule_death_overs + 1,
        coalesce(pp_last_over, least(rule_powerplay_overs, cast(ceil(allotted_overs) as integer))) + 1
    )                                              as death_first_over
from base
