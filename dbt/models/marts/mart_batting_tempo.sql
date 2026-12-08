-- Grain: batter x innings x stage, where stage = how many balls the batter had faced
-- (1-10, 11-20, 21-30, 31-50, 51+). Shows how fast a batter scores as an innings goes on,
-- and in which stage they get out.
-- dismissals = 1 in the stage where the innings ended in a dismissal (run-outs included; out
-- before facing a ball counts in 1-10). Super overs excluded, as in mart_batting_innings.
{% set stage_no -%}
    case when {n} <= 10 then 1 when {n} <= 20 then 2 when {n} <= 30 then 3 when {n} <= 50 then 4 else 5 end
{%- endset %}

with faced as (
    select match_key, innings_no, batter_key as player_key, runs_batter, is_four, is_six, is_batter_dot,
           row_number() over (partition by match_key, innings_no, batter_key
                              order by over_number, delivery_seq) as ball_no
    from {{ ref('fact_delivery') }}
    where is_ball_faced
    {% if not var('include_super_overs') %} and not is_super_over {% endif %}
),

per_stage as (
    select match_key, innings_no, player_key, {{ stage_no.replace('{n}', 'ball_no') }} as stage_no,
           count(*)                            as balls_faced,
           sum(runs_batter)                    as runs,
           count(*) filter (where is_four)     as fours,
           count(*) filter (where is_six)      as sixes,
           count(*) filter (where is_batter_dot) as dot_balls
    from faced
    group by all
),

outs as (
    select match_key, innings_no, player_key,
           {{ stage_no.replace('{n}', 'greatest(balls_faced, 1)') }} as stage_no
    from {{ ref('mart_batting_innings') }}
    where is_out
)

select
    k.match_key,
    k.innings_no,
    k.player_key,
    k.stage_no,
    ['1-10', '11-20', '21-30', '31-50', '51+'][k.stage_no] as stage,
    coalesce(s.balls_faced, 0)                            as balls_faced,
    coalesce(s.runs, 0)                                   as runs,
    coalesce(s.fours, 0)                                  as fours,
    coalesce(s.sixes, 0)                                  as sixes,
    coalesce(s.dot_balls, 0)                              as dot_balls,
    (o.player_key is not null)::int                       as dismissals
from (
    select match_key, innings_no, player_key, stage_no from per_stage
    union
    select match_key, innings_no, player_key, stage_no from outs
) k
left join per_stage s using (match_key, innings_no, player_key, stage_no)
left join outs o using (match_key, innings_no, player_key, stage_no)
