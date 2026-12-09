-- Balls and dots in mart_dot_pressure (batting) match mart_batting_phase; the curve's balls match too.
with dp as (
    select match_key, innings_no, player_key, phase, sum(balls) as balls
    from {{ ref('mart_dot_pressure') }} where role = 'batting' group by all
),
bp as (
    select match_key, innings_no, player_key, phase, balls_faced as balls
    from {{ ref('mart_batting_phase') }} where balls_faced > 0
),
curve as (select sum(balls) as balls from {{ ref('mart_dot_streak_curve') }})
select 'player' as what, coalesce(dp.match_key, bp.match_key) as match_key
from dp full join bp using (match_key, innings_no, player_key, phase)
where coalesce(dp.balls, 0) <> coalesce(bp.balls, 0)
union all
select 'curve', null from curve where balls <> (select sum(balls) from dp)
union all
select 'bowling', null where (select sum(balls) from {{ ref('mart_dot_pressure') }} where role = 'bowling')
                          <> (select sum(balls) from dp)
