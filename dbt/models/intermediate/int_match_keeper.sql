-- Grain: one row per side per match: who kept wicket.
-- The team IPL database names the keeper (IPL 2008-2022); elsewhere Cricsheet does not, so it is
-- inferred among the XI's players who have ever made a stumping (only a keeper can stump), by, in order:
--   1. stumpings in this match
--   2. stumpings for this side in this season and format
--   3. catches per match for this side in this season and format (keepers take the most)
--   4. stumpings per match in this format over the career
-- Format-specific on purpose: a Test keeper makes few stumpings, and a part-time keeper's white-ball
-- stumpings must not outweigh them. Checked: right for 94.6% of the 1,830 team-matches whose keeper
-- the IPL database names; men's Test keepers come out as expected (Gilchrist, Haddin, Prior, Dhoni,
-- Boucher, Pant 100% of their Tests, Watling 91%, Latham 5%).
-- When nobody in the XI has ever made a stumping (mostly associate and lower domestic cricket),
-- the keeper is taken to be the side's most frequent catcher that season and format
-- (keeper_source 'inferred from catches'). No row when the side has no catches recorded.
with w as (
    select w.fielder_key as player_key, w.match_key, w.bowling_team_key as team_key, w.season_key,
           m.match_format, (w.dismissal_kind = 'stumped')::int as s, (w.dismissal_kind = 'caught')::int as ct
    from {{ ref('fact_wicket') }} w
    join {{ ref('dim_match') }} m on m.match_key = w.match_key
    where w.fielder_key is not null
),

apps as (
    select b.player_key, b.team_key, m.season_key, m.match_format, count(*) as matches
    from {{ ref('bridge_match_player') }} b
    join {{ ref('dim_match') }} m on m.match_key = b.match_key
    group by all
),

career as (select player_key from w group by 1 having sum(s) >= 1),
by_match as (select player_key, match_key, sum(s) as stumpings from w group by all),
by_team_season as (
    select player_key, team_key, season_key, match_format, sum(s) as stumpings, sum(ct) as catches
    from w group by all
),
by_format as (select player_key, match_format, sum(s) as stumpings from w group by all),
apps_format as (select player_key, match_format, sum(matches) as matches from apps group by all),

cand as (
    select b.match_key, b.team_key, b.player_key,
           coalesce(bm.stumpings, 0) * 1000
         + coalesce(ts.stumpings, 0) * 10
         + coalesce(ts.catches, 0) * 5.0 / a.matches
         + coalesce(bf.stumpings, 0) * 10.0 / af.matches               as score
    from {{ ref('bridge_match_player') }} b
    join career c on c.player_key = b.player_key
    join {{ ref('dim_match') }} dm on dm.match_key = b.match_key
    join apps a
        on a.player_key = b.player_key and a.team_key = b.team_key
       and a.season_key = dm.season_key and a.match_format = dm.match_format
    join apps_format af on af.player_key = b.player_key and af.match_format = dm.match_format
    left join by_match bm on bm.player_key = b.player_key and bm.match_key = b.match_key
    left join by_team_season ts
        on ts.player_key = b.player_key and ts.team_key = b.team_key
       and ts.season_key = dm.season_key and ts.match_format = dm.match_format
    left join by_format bf on bf.player_key = b.player_key and bf.match_format = dm.match_format
),

known as (
    select match_key, team_key, any_value(player_key) filter (where is_keeper) as keeper_key
    from {{ ref('bridge_match_player') }}
    group by all
    having keeper_key is not null
),

inferred as (
    select match_key, team_key, arg_max(player_key, score) as keeper_key
    from cand
    group by all
),

fallback as (
    select b.match_key, b.team_key,
           arg_max(b.player_key, coalesce(ts.catches, 0) * 1.0 / a.matches) as keeper_key
    from {{ ref('bridge_match_player') }} b
    join {{ ref('dim_match') }} dm on dm.match_key = b.match_key
    join apps a
        on a.player_key = b.player_key and a.team_key = b.team_key
       and a.season_key = dm.season_key and a.match_format = dm.match_format
    left join by_team_season ts
        on ts.player_key = b.player_key and ts.team_key = b.team_key
       and ts.season_key = dm.season_key and ts.match_format = dm.match_format
    where not exists (select 1 from inferred i where i.match_key = b.match_key and i.team_key = b.team_key)
    group by all
    having max(coalesce(ts.catches, 0)) > 0
),

inferred_all as (
    select match_key, team_key, keeper_key, 'inferred' as keeper_source from inferred
    union all
    select match_key, team_key, keeper_key, 'inferred from catches' from fallback
)

select
    coalesce(k.match_key, i.match_key)                     as match_key,
    coalesce(k.team_key, i.team_key)                       as team_key,
    coalesce(k.keeper_key, i.keeper_key)                   as keeper_key,
    case when k.keeper_key is not null then 'team IPL database' else i.keeper_source end as keeper_source
from known k
full join inferred_all i on i.match_key = k.match_key and i.team_key = k.team_key
