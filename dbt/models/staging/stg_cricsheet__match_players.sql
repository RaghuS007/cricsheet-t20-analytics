-- info.players: the players listed per team. Since the IPL Impact Player rule (2023) this can
-- be 12 per side; replacements (impact/concussion/supersub) are detailed in stg_cricsheet__replacements.
{{ config(materialized='incremental', unique_key='match_id', incremental_strategy='delete+insert',
          post_hook=["{{ parse_remaining_groups() }}", "{{ delete_removed_matches('match_id') }}"]) }}

with src as (
    select
        match_id,
        updated_at as source_updated_at,
        json_transform(payload -> '$.info.players', '"MAP(VARCHAR, VARCHAR[])"') as players
    from {{ source('raw', 'match_json') }}
    where removed_from_source_at is null
      and match_type in {{ sql_in_list(var('match_types')) }}
      {{ changed_since_last_build() }}
      {{ full_rebuild_group() }}
),

teams as (
    select match_id, source_updated_at, unnest(map_entries(players)) as e
    from src
),

players as (
    select
        match_id,
        source_updated_at,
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
    mp.person_id as player_id,
    p.source_updated_at
from players p
left join {{ ref('stg_cricsheet__match_people') }} mp
    on mp.match_id = p.match_id
   and mp.person_name = p.player_name
