-- One row per delivery bowled (legal or not). This is the heaviest model: the full innings
-- tree is parsed once with json_transform and exploded innings -> overs -> deliveries.
-- Grain: (match_id, innings_no, over_number, delivery_seq).
{{ config(materialized='incremental', unique_key='match_id', incremental_strategy='delete+insert',
          post_hook="{{ delete_removed_matches('match_id') }}") }}

with src as (
    select
        match_id,
        updated_at as source_updated_at,
        json_transform(payload -> '$.innings', {{ cricsheet_innings_deliveries_type() }}) as innings
    from {{ source('raw', 'match_json') }}
    where removed_from_source_at is null
      and match_type in {{ sql_in_list(var('match_types')) }}
      {{ changed_since_last_build() }}
),

inn as (
    select match_id, source_updated_at, unnest(innings) as i, generate_subscripts(innings, 1) as innings_no
    from src
),

ovr as (
    select match_id, source_updated_at, innings_no, unnest(i.overs) as o
    from inn
),

dlv as (
    select
        match_id,
        source_updated_at,
        innings_no,
        o.over                                as over_index,       -- 0-based as in Cricsheet
        unnest(o.deliveries)                  as d,
        generate_subscripts(o.deliveries, 1)  as delivery_seq      -- 1-based, includes wides/no-balls
    from ovr
)

select
    match_id,
    innings_no,
    over_index + 1                           as over_number,
    delivery_seq,
    d.batter                                 as batter_name,
    d.bowler                                 as bowler_name,
    d.non_striker                            as non_striker_name,
    d.runs.batter                            as runs_batter,
    d.runs.extras                            as runs_extras,
    d.runs.total                             as runs_total,
    coalesce(d.runs.non_boundary, false)     as is_non_boundary,
    coalesce(d.extras.wides, 0)              as extras_wides,
    coalesce(d.extras.noballs, 0)            as extras_noballs,
    coalesce(d.extras.byes, 0)               as extras_byes,
    coalesce(d.extras.legbyes, 0)            as extras_legbyes,
    coalesce(d.extras.penalty, 0)            as extras_penalty,
    d.wickets                                as wickets,
    d.replacements                           as replacements,
    d.review                                 as review,
    source_updated_at
from dlv
