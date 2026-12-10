-- Grain: player x T20 match (everyone in the listed XI, impact substitutes included). Fantasy points
-- under the app's own scoring (seeds/fantasy_rules.csv: points; thresholds are below), modelled on
-- common T20 fantasy games. Super overs excluded. Limits of the data: a shared run-out credits only
-- the first-named fielder; the duck penalty applies to every player (roles are not reliable enough).
-- Extra inputs for re-scoring under other platforms' rules (cricket.fantasy_platforms): dot balls bowled,
-- shared run-outs credited to every fielder named (int_wicket_fielder), batting position, and whether
-- the player kept wicket (int_match_keeper).
with r as (
    pivot (select rule, points from {{ ref('fantasy_rules') }}) on rule using first(points)
),

xi as (
    select b.match_key, b.player_key, b.team_key,
           case when f.team1_key = b.team_key then f.team2_key else f.team1_key end as opp_team_key
    from {{ ref('bridge_match_player') }} b
    join {{ ref('fact_match') }} f on f.match_key = b.match_key
    where f.match_format = 't20'
    -- a few source matches list one registry ID on both sides (two people sharing an ID): keep one row
    qualify row_number() over (partition by b.match_key, b.player_key order by b.listed_position, b.team_key) = 1
),

bat as (
    select match_key, player_key, sum(runs) as runs, sum(balls_faced) as balls_faced, sum(fours) as fours,
           sum(sixes) as sixes, bool_or(is_duck) as is_duck, min(batting_position) as batting_position
    from {{ ref('mart_batting_innings') }} where match_format = 't20' group by all
),

bowl as (
    select match_key, player_key, sum(legal_balls) as legal_balls, sum(runs_conceded) as runs_conceded,
           sum(wickets) as wickets, sum(maidens) as maidens, sum(dot_balls) as dot_balls_bowled
    from {{ ref('mart_bowling_innings') }} where match_format = 't20' group by all
),

w as (select * from {{ ref('fact_wicket') }} where not is_super_over),

fld as (
    select match_key, player_key,
           count(*) filter (where kind = 'catch')    as catches,
           count(*) filter (where kind = 'stumping') as stumpings,
           count(*) filter (where kind = 'ro_direct') as run_outs_direct,
           count(*) filter (where kind = 'ro_shared') as run_outs_shared,
           count(*) filter (where kind = 'lbw_bowled') as lbw_bowled
    from (
        select match_key, fielder_key as player_key, 'catch' as kind from w where dismissal_kind = 'caught'
        union all select match_key, bowler_key, 'catch' from w where dismissal_kind = 'caught and bowled'
        union all select match_key, fielder_key, 'stumping' from w where dismissal_kind = 'stumped'
        union all select match_key, fielder_key, 'ro_direct' from w where dismissal_kind = 'run out' and n_fielders = 1
        union all select match_key, fielder_key, 'ro_shared' from w where dismissal_kind = 'run out' and n_fielders >= 2
        union all select match_key, bowler_key, 'lbw_bowled' from w where dismissal_kind in ('bowled', 'lbw')
    ) where player_key is not null
    group by all
),

ro_all as (
    select f.match_key, f.fielder_key as player_key, count(*) as run_outs_shared_all
    from {{ ref('int_wicket_fielder') }} f
    join {{ ref('fact_innings') }} fi on fi.match_key = f.match_key and fi.innings_no = f.innings_no
    where f.dismissal_kind = 'run out' and f.n_fielders >= 2 and not fi.is_super_over and f.fielder_key is not null
    group by all
),

j as (
    select
        xi.*,
        coalesce(bat.runs, 0) as runs, coalesce(bat.balls_faced, 0) as balls_faced,
        coalesce(bat.fours, 0) as fours, coalesce(bat.sixes, 0) as sixes, coalesce(bat.is_duck, false) as is_duck,
        coalesce(bowl.legal_balls, 0) as legal_balls, coalesce(bowl.runs_conceded, 0) as runs_conceded,
        coalesce(bowl.wickets, 0) as wickets, coalesce(bowl.maidens, 0) as maidens,
        coalesce(fld.lbw_bowled, 0) as lbw_bowled, coalesce(fld.catches, 0) as catches,
        coalesce(fld.stumpings, 0) as stumpings, coalesce(fld.run_outs_direct, 0) as run_outs_direct,
        coalesce(fld.run_outs_shared, 0) as run_outs_shared,
        coalesce(ro_all.run_outs_shared_all, 0) as run_outs_shared_all,
        coalesce(bowl.dot_balls_bowled, 0) as dot_balls_bowled,
        bat.batting_position,
        coalesce(k.keeper_key = xi.player_key, false) as is_keeper,
        100.0 * bat.runs / nullif(bat.balls_faced, 0) as sr,
        6.0 * bowl.runs_conceded / nullif(bowl.legal_balls, 0) as econ
    from xi
    left join bat using (match_key, player_key)
    left join bowl using (match_key, player_key)
    left join fld using (match_key, player_key)
    left join ro_all using (match_key, player_key)
    left join {{ ref('int_match_keeper') }} k on k.match_key = xi.match_key and k.team_key = xi.team_key
),

p as (
    select j.*,
        r.run * runs + r.four * fours + r.six * sixes
        + case when runs >= 100 then r.hundred when runs >= 50 then r.fifty when runs >= 30 then r.thirty else 0 end
        + case when is_duck then r.duck else 0 end
        + case when balls_faced < 10 then 0
               when sr > 170 then r.sr_170 when sr >= 150 then r.sr_150 when sr >= 130 then r.sr_130
               when sr < 50 then r.sr_lt50 when sr < 60 then r.sr_50 when sr < 70 then r.sr_60 else 0 end
            as bat_points,
        r.wicket * wickets + r.lbw_bonus * lbw_bowled + r.maiden * maidens
        + case when wickets >= 5 then r.five_wickets when wickets = 4 then r.four_wickets
               when wickets = 3 then r.three_wickets else 0 end
        + case when legal_balls < 12 then 0
               when econ < 5 then r.econ_lt5 when econ < 6 then r.econ_5 when econ <= 7 then r.econ_6
               when econ > 12 then r.econ_gt12 when econ > 11 then r.econ_11 when econ >= 10 then r.econ_10 else 0 end
            as bowl_points,
        r.catch * catches + case when catches >= 3 then r.three_catches else 0 end
        + r.stumping * stumpings + r.run_out_direct * run_outs_direct + r.run_out_shared * run_outs_shared
            as field_points,
        r.xi as xi_points
    from j cross join r
)

select
    p.match_key, p.player_key, pl.player_name, pl.inferred_role,
    p.team_key, t.franchise_name, p.opp_team_key, o.franchise_name as opp_franchise_name,
    ctx.start_date, ctx.season_key, ctx.season_start_year, ctx.competition_key, ctx.competition_short_name,
    ctx.venue_key, ctx.venue_name, ctx.gender, ctx.team_type,
    p.* exclude (match_key, player_key, team_key, opp_team_key, sr, econ),
    p.bat_points + p.bowl_points + p.field_points + p.xi_points as points
from p
join {{ ref('mart_match_context') }} ctx on ctx.match_key = p.match_key
left join {{ ref('dim_player') }} pl on pl.player_key = p.player_key
left join {{ ref('dim_team') }} t on t.team_key = p.team_key
left join {{ ref('dim_team') }} o on o.team_key = p.opp_team_key
