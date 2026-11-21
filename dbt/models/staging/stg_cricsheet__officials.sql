-- info.officials: umpires, tv_umpires, reserve_umpires, match_referees.
with src as (
    select
        match_id,
        json_transform(payload -> '$.info.officials', '"MAP(VARCHAR, VARCHAR[])"') as officials
    from {{ source('raw', 'match_json') }}
    where removed_from_source_at is null
      and match_type in {{ sql_in_list(var('match_types')) }}
),

roles as (
    select match_id, unnest(map_entries(officials)) as e
    from src
),

people as (
    select match_id, e.key as official_role, unnest(e.value) as official_name
    from roles
)

select
    p.match_id,
    p.official_role,
    p.official_name,
    mp.person_id as official_id
from people p
left join {{ ref('stg_cricsheet__match_people') }} mp
    on mp.match_id = p.match_id
   and mp.person_name = p.official_name
