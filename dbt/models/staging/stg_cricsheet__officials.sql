-- info.officials: umpires, tv_umpires, reserve_umpires, match_referees.
{{ config(materialized='incremental', unique_key='match_id', incremental_strategy='delete+insert',
          post_hook=["{{ parse_remaining_groups() }}", "{{ delete_removed_matches('match_id') }}"]) }}

with src as (
    select
        match_id,
        updated_at as source_updated_at,
        json_transform(payload -> '$.info.officials', '"MAP(VARCHAR, VARCHAR[])"') as officials
    from {{ source('raw', 'match_json') }}
    where removed_from_source_at is null
      and match_type in {{ sql_in_list(var('match_types')) }}
      {{ changed_since_last_build() }}
      {{ full_rebuild_group() }}
),

roles as (
    select match_id, source_updated_at, unnest(map_entries(officials)) as e
    from src
),

people as (
    select match_id, source_updated_at, e.key as official_role, unnest(e.value) as official_name
    from roles
)

select
    p.match_id,
    p.official_role,
    p.official_name,
    mp.person_id as official_id,
    p.source_updated_at
from people p
left join {{ ref('stg_cricsheet__match_people') }} mp
    on mp.match_id = p.match_id
   and mp.person_name = p.official_name
