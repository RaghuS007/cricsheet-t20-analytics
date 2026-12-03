-- One row per innings (including super-over innings). innings_no is the 1-based position
-- in the document: 1, 2 = regulation; 3+ = super overs (one match has 3 super overs = 8 innings).
{{ config(materialized='incremental', unique_key='match_id', incremental_strategy='delete+insert',
          post_hook=["{{ parse_remaining_groups() }}", "{{ delete_removed_matches('match_id') }}"]) }}

with src as (
    select
        match_id,
        updated_at as source_updated_at,
        json_transform(payload -> '$.innings', {{ cricsheet_innings_header_type() }}) as innings
    from {{ source('raw', 'match_json') }}
    where removed_from_source_at is null
      and match_type in {{ sql_in_list(var('match_types')) }}
      {{ changed_since_last_build() }}
      {{ full_rebuild_group() }}
),

inn as (
    select
        match_id,
        source_updated_at,
        unnest(innings)                 as i,
        generate_subscripts(innings, 1) as innings_no
    from src
)

select
    match_id,
    innings_no,
    i.team                               as batting_team_name,
    coalesce(i.super_over, false)        as is_super_over,
    i.target.runs                        as target_runs,
    i.target.overs                       as target_overs,
    coalesce(i.declared, false)          as is_declared,
    coalesce(i.forfeited, false)         as is_forfeited,
    coalesce(i.penalty_runs.pre, 0)      as penalty_runs_pre,
    coalesce(i.penalty_runs.post, 0)     as penalty_runs_post,
    i.absent_hurt                        as absent_hurt_names,
    i.miscounted_overs is not null       as has_miscounted_overs,
    i.miscounted_overs                   as miscounted_overs_json,
    i.powerplays                         as powerplays,
    len(i.overs)                         as n_overs_recorded,
    source_updated_at
from inn
