-- info.registry.people: every person named in a match (players, officials, substitutes)
-- mapped to their stable Cricsheet identifier. ALL downstream joins on people go through
-- this table, so spelling variants ("V Kohli" vs "Virat Kohli") never split a player.
{{ config(materialized='incremental', unique_key='match_id', incremental_strategy='delete+insert',
          post_hook=["{{ parse_remaining_groups() }}", "{{ delete_removed_matches('match_id') }}"]) }}

with src as (
    select
        match_id,
        updated_at as source_updated_at,
        json_transform(payload -> '$.info.registry.people', '"MAP(VARCHAR, VARCHAR)"') as people
    from {{ source('raw', 'match_json') }}
    where removed_from_source_at is null
      and match_type in {{ sql_in_list(var('match_types')) }}
      {{ changed_since_last_build() }}
      {{ full_rebuild_group() }}
),

entries as (
    select match_id, source_updated_at, unnest(map_entries(people)) as e
    from src
)

select
    match_id,
    e.key   as person_name,
    e.value as person_id,
    source_updated_at
from entries
