-- One row per match: the `info` block flattened and typed.
{{ config(materialized='incremental', unique_key='match_id', incremental_strategy='delete+insert',
          post_hook=["{{ parse_remaining_groups() }}", "{{ delete_removed_matches('match_id') }}"]) }}

with src as (
    select
        match_id,
        sha256,
        revision,
        data_version,
        updated_at,
        json_transform(payload -> '$.info', {{ cricsheet_info_type() }}) as info
    from {{ source('raw', 'match_json') }}
    where removed_from_source_at is null
      and match_type in {{ sql_in_list(var('match_types')) }}
      {{ changed_since_last_build() }}
      {{ full_rebuild_group() }}
)

select
    match_id,
    info.match_type                                   as match_type,
    info.match_type_number                            as match_type_number,
    case when info.match_type in ('ODI', 'ODM') then 'odi'
         when info.match_type in ('Test', 'MDM') then 'test'   -- Tests + domestic first-class
         else 't20' end
                                                      as match_format,
    info.match_type_number is not null                as is_official_international,
    info.gender                                       as gender,
    info.team_type                                    as team_type,
    trim(info.season)                                 as season_label,
    list_min(info.dates)                              as start_date,
    list_max(info.dates)                              as end_date,
    len(info.dates)                                   as n_scheduled_days,
    nullif(trim(info.city), '')                       as city_raw,
    trim(info.venue)                                  as venue_raw,
    info.event.name                                   as event_name,
    try_cast(info.event.match_number as integer)      as event_match_number,
    info.event.stage                                  as event_stage,
    info.event."group"                                as event_group,
    info.teams[1]                                     as team1_name,
    info.teams[2]                                     as team2_name,
    len(info.teams)                                   as n_teams,
    info.toss.winner                                  as toss_winner_name,
    info.toss.decision                                as toss_decision,
    coalesce(info.toss.uncontested, false)            as is_toss_uncontested,
    info.outcome.winner                               as outcome_winner_name,
    info.outcome.by.runs                              as win_by_runs,
    info.outcome.by.wickets                           as win_by_wickets,
    info.outcome.by.innings                           as win_by_innings,
    info.outcome.result                               as outcome_result,
    info.outcome.method                               as outcome_method,
    info.outcome.eliminator                           as outcome_eliminator_name,
    info.outcome.bowl_out                             as outcome_bowl_out_name,
    info.player_of_match                              as player_of_match_names,
    coalesce(info.balls_per_over, 6)                  as balls_per_over,
    info.overs                                        as scheduled_overs,
    info.missing is not null                          as has_missing_info,
    info.supersubs is not null                        as has_supersubs,
    sha256                                            as source_sha256,
    revision                                          as source_revision,
    data_version                                      as source_data_version,
    updated_at                                        as source_updated_at
from src
