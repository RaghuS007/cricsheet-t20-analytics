-- Grain: one row per multi-day match with a 4th innings: the chasing side, its target and the result.
-- Cricsheet carries no target for multi-day cricket, so it is derived:
--   target = all the fielding side's runs - the chasing side's earlier runs + 1
-- (works with the follow-on, which only changes the batting order). Runs include extras and
-- penalty runs as fact_innings records them.
with inns as (
    select fi.match_key, fi.innings_no, fi.batting_team_key, fi.bowling_team_key, fi.runs, fi.wickets, fi.is_all_out
    from {{ ref('fact_innings') }} fi
    join {{ ref('mart_match_context') }} m on m.match_key = fi.match_key
    where m.match_format = 'test' and not fi.is_super_over
),

fourth as (
    select
        f.match_key,
        f.batting_team_key                                        as chasing_team_key,
        f.bowling_team_key                                        as defending_team_key,
        f.runs                                                    as chase_runs,
        f.wickets                                                 as chase_wickets,
        f.is_all_out,
        (select sum(x.runs) from inns x where x.match_key = f.match_key and x.batting_team_key = f.bowling_team_key)
      - (select coalesce(sum(x.runs), 0) from inns x
         where x.match_key = f.match_key and x.batting_team_key = f.batting_team_key and x.innings_no < 4)
      + 1                                                         as target
    from inns f
    where f.innings_no = 4
)

select
    f.*,
    m.* exclude (match_key),
    ct.team_name                                                  as chasing_team_name,
    dt.team_name                                                  as defending_team_name,
    t.is_win                                                      as chase_won,
    t.is_loss                                                     as chase_lost,
    t.is_draw or t.is_tie                                         as chase_drawn
from fourth f
join {{ ref('mart_match_context') }} m on m.match_key = f.match_key
join {{ ref('mart_team_match') }} t on t.match_key = f.match_key and t.team_key = f.chasing_team_key
left join {{ ref('dim_team') }} ct on ct.team_key = f.chasing_team_key
left join {{ ref('dim_team') }} dt on dt.team_key = f.defending_team_key
where f.target > 0
