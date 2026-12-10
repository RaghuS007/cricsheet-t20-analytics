-- Grain: player x match (everyone in a listed XI), fielding: catches (as keeper and in the field),
-- caught-and-bowled, stumpings, run-outs. Zeros for players who took nothing, so per-match rates
-- are fair. Super overs excluded.
--   run_outs        = run-outs the player is named in (each fielder named is credited)
--   run_outs_direct = run-outs where the player is the only fielder named (a direct hit, or the
--                     keeper / bowler breaking the stumps alone)
-- When a keeper hands over mid-match, both are credited their stumpings but only one is is_keeper.
-- Substitute fielders not in the listed XI are not included (their catches count for no one here).
with fd as (
    select f.*
    from {{ ref('int_wicket_fielder') }} f
    join {{ ref('fact_innings') }} fi on fi.match_key = f.match_key and fi.innings_no = f.innings_no
    where not fi.is_super_over and f.fielder_key is not null
),

fielder as (
    select match_key, fielder_key as player_key,
           count(*) filter (where dismissal_kind = 'caught')                       as catches,
           count(*) filter (where dismissal_kind = 'stumped')                      as stumpings,
           count(*) filter (where dismissal_kind = 'run out')                      as run_outs,
           count(*) filter (where dismissal_kind = 'run out' and n_fielders = 1)   as run_outs_direct
    from fd
    group by all
),

cab as (
    select match_key, bowler_key as player_key, count(*) as caught_and_bowled
    from {{ ref('fact_wicket') }}
    where dismissal_kind = 'caught and bowled' and not is_super_over and bowler_key is not null
    group by all
)

select
    b.match_key,
    b.player_key,
    p.player_name,
    b.team_key,
    t.team_name,
    t.franchise_name,
    coalesce(k.keeper_key = b.player_key, false)                          as is_keeper,
    k.keeper_source,
    coalesce(f.catches, 0)                                                 as catches,
    case when k.keeper_key = b.player_key then coalesce(f.catches, 0) else 0 end as keeper_catches,
    case when k.keeper_key = b.player_key then 0 else coalesce(f.catches, 0) end as field_catches,
    coalesce(c.caught_and_bowled, 0)                                       as caught_and_bowled,
    coalesce(f.stumpings, 0)                                               as stumpings,
    coalesce(f.run_outs, 0)                                                as run_outs,
    coalesce(f.run_outs_direct, 0)                                         as run_outs_direct,
    m.* exclude (match_key)
from {{ ref('bridge_match_player') }} b
join {{ ref('mart_match_context') }} m on m.match_key = b.match_key
left join fielder f on f.match_key = b.match_key and f.player_key = b.player_key
left join cab c on c.match_key = b.match_key and c.player_key = b.player_key
left join {{ ref('int_match_keeper') }} k on k.match_key = b.match_key and k.team_key = b.team_key
left join {{ ref('dim_player') }} p on p.player_key = b.player_key
left join {{ ref('dim_team') }} t on t.team_key = b.team_key
-- a few registry ids sit on both sides of a match (two people sharing one id): keep one row
qualify row_number() over (partition by b.match_key, b.player_key order by b.listed_position, b.team_key) = 1
