-- info.players: the players listed per team. Since the IPL Impact Player rule (2023) this can
-- be 12 per side; replacements (impact/concussion/supersub) are detailed in stg_cricsheet__replacements.
with src as (
    select
        match_id,
        json_transform(payload -> '$.info.players', '"MAP(VARCHAR, VARCHAR[])"') as players
    from {{ source('raw', 'match_json') }}
    where removed_from_source_at is null
      and match_type in {{ sql_in_list(var('match_types')) }}
),

teams as (
    select match_id, unnest(map_entries(players)) as e
    from src
),

players as (
    select
        match_id,
        e.key                          as team_name,
        unnest(e.value)                as player_name,
        generate_subscripts(e.value, 1) as listed_position
    from teams
)

select
    p.match_id,
    p.team_name,
    p.player_name,
    p.listed_position,
    mp.person_id as player_id
from players p
left join {{ ref('stg_cricsheet__match_people') }} mp
    on mp.match_id = p.match_id
   and mp.person_name = p.player_name
