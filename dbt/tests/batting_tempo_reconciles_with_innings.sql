-- mart_batting_tempo splits each batting innings into stages: per innings, its balls and runs
-- must add up to mart_batting_innings, and it must hold exactly one dismissal for an innings
-- that ended out.
select i.match_key, i.innings_no, i.player_key,
       i.balls_faced, t.balls_faced as tempo_balls, i.runs, t.runs as tempo_runs,
       i.is_out, t.dismissals as tempo_dismissals
from {{ ref('mart_batting_innings') }} i
left join (
    select match_key, innings_no, player_key,
           sum(balls_faced) as balls_faced, sum(runs) as runs, sum(dismissals) as dismissals
    from {{ ref('mart_batting_tempo') }}
    group by all
) t using (match_key, innings_no, player_key)
where coalesce(t.balls_faced, 0) <> i.balls_faced
   or coalesce(t.runs, 0) <> i.runs
   or coalesce(t.dismissals, 0) <> i.is_out::int
