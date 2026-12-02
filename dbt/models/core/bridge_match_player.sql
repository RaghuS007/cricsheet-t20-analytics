-- Grain: (match, team, player). Who was listed for each side, plus substitution roles:
-- impact players (IPL 2023+), concussion substitutes, and supersubs (2005 ODI-era rule, BBL use).
-- is_captain / is_keeper come from the team IPL database (IPL 2008-2022 only; Cricsheet doesn't
-- record them). They are NULL (unknown) for every match that source doesn't cover.
with listed as (
    select p.match_id, p.team_name, p.player_id, p.listed_position, m.gender
    from {{ ref('stg_cricsheet__match_players') }} p
    join {{ ref('stg_cricsheet__matches') }} m using (match_id)
),

people as (
    select match_id, person_name, person_id from {{ ref('stg_cricsheet__match_people') }}
),

repl as (
    select r.match_id, r.reason, pin.person_id as in_id, pout.person_id as out_id
    from {{ ref('stg_cricsheet__replacements') }} r
    left join people pin  on pin.match_id = r.match_id and pin.person_name = r.player_in_name
    left join people pout on pout.match_id = r.match_id and pout.person_name = r.player_out_name
    where r.replacement_kind = 'match'
),

played as (
    select match_key, batter_key as player_key, true as batted, false as bowled from {{ ref('fact_delivery') }}
    union all
    select match_key, non_striker_key, true, false from {{ ref('fact_delivery') }}
    union all
    select match_key, bowler_key, false, true from {{ ref('fact_delivery') }}
),

team_roles as (
    select l.match_key, m.player_key, bool_or(p.is_captain) as is_captain, bool_or(p.is_keeper) as is_keeper
    from {{ ref('stg_mssql__ipl_player_match') }} p
    join {{ ref('int_mssql_match_link') }} l using (source_match_id)
    join {{ ref('int_mssql_player_map') }} m using (source_player_id)
    where l.link_status = 'linked' and m.is_accepted
    group by all
),

covered as (
    select match_key from {{ ref('int_mssql_match_link') }} where link_status = 'linked'
),

played_agg as (
    select match_key, player_key, bool_or(batted) as batted, bool_or(bowled) as bowled
    from played
    group by all
)

select
    l.match_id                                                     as match_key,
    {{ team_key('l.team_name', 'l.gender') }}                      as team_key,
    l.player_id                                                    as player_key,
    l.listed_position,
    exists (select 1 from repl r where r.match_id = l.match_id and r.in_id = l.player_id and r.reason = 'impact_player')
                                                                   as is_impact_player_in,
    exists (select 1 from repl r where r.match_id = l.match_id and r.out_id = l.player_id and r.reason = 'impact_player')
                                                                   as is_impact_player_out,
    exists (select 1 from repl r where r.match_id = l.match_id and r.in_id = l.player_id and r.reason = 'concussion_substitute')
                                                                   as is_concussion_sub_in,
    exists (select 1 from repl r where r.match_id = l.match_id and r.in_id = l.player_id and r.reason = 'supersub')
                                                                   as is_supersub_in,
    coalesce(pa.batted, false)                                     as batted,
    coalesce(pa.bowled, false)                                     as bowled,
    case when cv.match_key is not null then coalesce(tr.is_captain, false) end as is_captain,
    case when cv.match_key is not null then coalesce(tr.is_keeper, false) end  as is_keeper
from listed l
left join played_agg pa on pa.match_key = l.match_id and pa.player_key = l.player_id
left join team_roles tr on tr.match_key = l.match_id and tr.player_key = l.player_id
left join covered cv on cv.match_key = l.match_id
