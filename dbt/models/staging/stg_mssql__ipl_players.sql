-- One row per player in the team's IPL player master (SQL Server), cleaned and normalised to
-- the same vocabularies as the Wikidata/Wikipedia enrichment. Mapping to Cricsheet player_key
-- happens in int_mssql_player_map.
with src as (
    select
        Player_Id                                   as source_player_id,
        trim(regexp_replace(Player_Name, '[[:space:]\x{00A0}]+', ' ', 'g'))   as player_name,
        nullif(trim(regexp_replace("Full Name", '[[:space:]\x{00A0}]+', ' ', 'g')), '') as full_name,
        DOB                                         as date_of_birth,
        Batting_hand                                as batting_hand_raw,
        -- primary style only: 'Right arm Offbreak, Legbreak Googly' -> 'right arm offbreak'
        split_part({{ norm_text('Bowling_skill') }}, ',', 1) as bowl,
        Bowling_skill                               as bowling_raw,
        Role                                        as role_raw,
        trim(regexp_replace(Country_Name, '[[:space:]\x{00A0}]+', ' ', 'g')) as country_raw
    from {{ source('raw_mssql', 'dim_player_master_2022') }}
),

bowling as (
    select
        *,
        case when regexp_matches(bowl, 'left[- ]arm|\bsla\b') then 'left'
             when regexp_matches(bowl, 'right[- ]arm') then 'right' end                  as arm_explicit,
        -- ordered, most specific first (same rules as normalize.py)
        case
            when regexp_matches(bowl, 'left[- ]arm (unorthodox|wrist|chinaman)|chinaman') then 'wrist'
            when regexp_matches(bowl, '(slow )?left[- ]arm orthodox|\borthodox\b')     then 'orthodox'
            when regexp_matches(bowl, 'leg[- ]?(break|spin)|googly|wrist[- ]spin')     then 'leg-break'
            when regexp_matches(bowl, 'off[- ]?(break|spin)|finger[- ]spin')           then 'off-break'
            when regexp_matches(bowl, 'fast[- ]medium|medium[- ]fast')                 then 'fast-medium'
            when regexp_matches(bowl, '\bfast\b|\bpace\b|\bseam')                      then 'fast'
            when regexp_matches(bowl, 'medium')                                         then 'medium'
            when regexp_matches(bowl, '\bspin\b|slow')                                  then 'spin'
        end                                                                              as style_rule
    from src
),

resolved as (
    select
        *,
        case when style_rule in ('wrist', 'orthodox') then 'left'
             else coalesce(arm_explicit, case when style_rule in ('leg-break', 'off-break') then 'right' end)
        end                                                                              as bowling_arm
    from bowling
)

select
    source_player_id,
    player_name,
    {{ norm_text('player_name') }}                                                       as name_norm,
    full_name,
    date_of_birth,
    {{ norm_batting_hand('batting_hand_raw') }}                                          as batting_hand,
    bowling_arm,
    case when style_rule in ('wrist', 'orthodox', 'leg-break', 'off-break', 'spin') then 'spin'
         when style_rule is not null then 'pace' end                                     as bowling_type,
    case style_rule
        when 'wrist'    then 'Left-arm wrist-spin'
        when 'orthodox' then 'Left-arm orthodox'
        else case when style_rule is not null
                  then upper(left(coalesce(bowling_arm, 'unknown'), 1)) || substr(coalesce(bowling_arm, 'unknown'), 2)
                       || '-arm ' || style_rule end
    end                                                                                  as bowling_style,
    bowling_raw,
    {{ norm_role('role_raw') }}                                                          as playing_role,
    {{ norm_role_detail('role_raw') }}                                                   as playing_role_detail,
    case lower(country_raw)
        when 'zimbabwea' then 'Zimbabwe'
        else upper(left(country_raw, 1)) || substr(country_raw, 2)
    end                                                                                  as country
from resolved
