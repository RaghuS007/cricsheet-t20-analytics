-- Grain: one row per team per match (two rows per match). Basis for the Team and
-- Head-to-Head pages: self-join on match_key to get the opponent's row.
with fm as (select * from {{ ref('fact_match') }}),

sides as (
    select match_key, team1_key as team_key, team2_key as opponent_key from fm
    union all
    select match_key, team2_key, team1_key from fm
),

-- captain / wicket-keeper per side (team IPL database: IPL 2008-2022 only, NULL elsewhere)
roles as (
    select match_key, team_key,
           any_value(player_key) filter (where is_captain) as captain_key,
           any_value(player_key) filter (where is_keeper)  as keeper_key
    from {{ ref('bridge_match_player') }}
    where is_captain is not null
    group by all
),

inn as (
    select match_key, batting_team_key, bowling_team_key, runs, wickets, legal_balls, balls_per_over
    from {{ ref('fact_innings') }}
    where not is_super_over
),

-- Totals per side: in multi-day cricket each team bats (and bowls) up to twice.
bat as (
    select match_key, batting_team_key as team_key, sum(runs) as runs, sum(wickets) as wickets,
           sum(legal_balls) as legal_balls, any_value(balls_per_over) as balls_per_over
    from inn group by all
),

bowl as (
    select match_key, bowling_team_key as team_key, sum(runs) as runs, sum(wickets) as wickets,
           sum(legal_balls) as legal_balls, any_value(balls_per_over) as balls_per_over
    from inn group by all
)

select
    s.match_key,
    s.team_key,
    t.team_name,
    t.franchise_key,
    t.franchise_name,
    s.opponent_key,
    o.team_name                                                  as opponent_name,
    o.franchise_name                                             as opponent_franchise_name,
    ctx.* exclude (match_key),
    fm.result_type,
    fm.decided_by,
    fm.is_dls,
    fm.has_super_over,
    -- Outcome flags are mutually exclusive. A tie settled by super over / bowl-out counts as a
    -- win/loss (as in league tables); is_tie means a tie with no tie-breaker.
    coalesce(fm.winner_team_key = s.team_key, false)             as is_win,
    coalesce(fm.winner_team_key <> s.team_key, false)            as is_loss,
    fm.result_type = 'tie' and fm.winner_team_key is null        as is_tie,
    fm.result_type = 'no_result'                                 as is_no_result,
    fm.result_type = 'draw'                                      as is_draw,
    fm.result_type = 'tie'                                       as is_tied_after_regulation,
    fm.decided_by in ('super_over', 'bowl_out')                  as is_decided_by_tiebreak,
    fm.toss_winner_team_key = s.team_key                         as won_toss,
    fm.toss_decision,
    fm.batting_first_team_key = s.team_key                       as batted_first,
    case when fm.winner_team_key = s.team_key then fm.win_by_runs end    as won_by_runs,
    case when fm.winner_team_key = s.team_key then fm.win_by_wickets end as won_by_wickets,
    coalesce(bat.runs, 0)                                        as runs_scored,
    coalesce(bat.wickets, 0)                                     as wickets_lost,
    coalesce(bat.legal_balls, 0)                                 as balls_faced,
    coalesce(bowl.runs, 0)                                       as runs_conceded,
    coalesce(bowl.wickets, 0)                                    as wickets_taken,
    coalesce(bowl.legal_balls, 0)                                as balls_bowled,
    coalesce(bat.balls_per_over, bowl.balls_per_over)            as balls_per_over,
    r.captain_key,
    cp.player_name                                               as captain_name,
    r.keeper_key,
    kp.player_name                                               as keeper_name
from sides s
join fm using (match_key)
join {{ ref('mart_match_context') }} ctx using (match_key)
left join bat  on bat.match_key = s.match_key and bat.team_key = s.team_key
left join bowl on bowl.match_key = s.match_key and bowl.team_key = s.team_key
left join {{ ref('dim_team') }} t on t.team_key = s.team_key
left join {{ ref('dim_team') }} o on o.team_key = s.opponent_key
left join roles r on r.match_key = s.match_key and r.team_key = s.team_key
left join {{ ref('dim_player') }} cp on cp.player_key = r.captain_key
left join {{ ref('dim_player') }} kp on kp.player_key = r.keeper_key
