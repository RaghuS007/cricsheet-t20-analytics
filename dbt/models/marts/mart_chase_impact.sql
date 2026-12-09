-- Grain: player x chase x role (batting / bowling). Win probability added (WPA) in a T20 or
-- one-day chase, from mart_chase_wp, in probability units (0.10 = 10 points).
--   batting: the change on each ball the player faced, plus the change on the ball they were
--            dismissed (a run-out at the non-striker's end goes to the batter run out, not the
--            striker). Wides are not faced, so their change is the bowler's alone.
--   bowling: minus the change on every ball they bowled (extras and run-outs included), so it
--            sums to the chase's whole swing.
-- Chases only: no win-probability model exists before a target is set, so first-innings
-- contributions are not measured. Chases with no model (too few in their format) are left out.
with d as (
    select
        s.match_key, s.batter_key, s.bowler_key, s.player_out_key, s.n_dismissals,
        s.runs_batter, s.runs_total, s.is_legal_ball, s.chasing_won,
        fd.is_ball_faced, fd.n_bowler_wickets, fd.bowler_runs_conceded, fd.batting_team_key, fd.bowling_team_key,
        w.wp_after - w.wp_before as delta
    from {{ ref('mart_chase_state') }} s
    join {{ ref('mart_chase_wp') }} w using (delivery_key)
    join {{ ref('fact_delivery') }} fd using (delivery_key)
    where w.wp_before is not null
),

batting as (
    -- on strike: balls faced, unless the ball dismissed the other batter
    select match_key, batter_key as player_key, batting_team_key as team_key, chasing_won,
           delta, is_ball_faced, runs_batter,
           (n_dismissals > 0 and player_out_key = batter_key) as was_out
    from d
    where is_ball_faced and not (n_dismissals > 0 and player_out_key is distinct from batter_key)
    union all
    -- dismissed on a ball they did not face (non-striker run out, or stumped / run out off a wide)
    select match_key, player_out_key, batting_team_key, chasing_won, delta, false, 0, true
    from d
    where n_dismissals > 0 and player_out_key is not null
      and (player_out_key is distinct from batter_key or not is_ball_faced)
),

bat_agg as (
    select match_key, player_key, 'batting' as role, any_value(team_key) as team_key,
           any_value(chasing_won) as team_won,
           sum(delta) as wpa,
           count(*) filter (where is_ball_faced) as balls,
           sum(runs_batter) as runs,
           count(*) filter (where was_out) as wickets
    from batting
    group by all
),

bowl_agg as (
    select match_key, bowler_key as player_key, 'bowling' as role, any_value(bowling_team_key) as team_key,
           not any_value(chasing_won) as team_won,
           -sum(delta) as wpa,
           count(*) filter (where is_legal_ball) as balls,
           sum(bowler_runs_conceded) as runs,   -- charged to the bowler (no byes / leg-byes)
           sum(n_bowler_wickets) as wickets   -- bowler-credited (not run-outs)
    from d
    group by all
)

select
    a.match_key,
    a.player_key,
    p.player_name,
    a.role,
    a.team_key,
    t.team_name,
    t.franchise_name,
    a.team_won,
    a.wpa,
    a.balls,
    a.runs,
    coalesce(a.wickets, 0) as wickets,
    ctx.* exclude (match_key)
from (select * from bat_agg union all select * from bowl_agg) a
join {{ ref('mart_match_context') }} ctx using (match_key)
left join {{ ref('dim_player') }} p on p.player_key = a.player_key
left join {{ ref('dim_team') }} t on t.team_key = a.team_key
