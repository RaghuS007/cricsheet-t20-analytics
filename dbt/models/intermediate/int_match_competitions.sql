-- Map Cricsheet event names to analysable competitions, one row per match.
-- Club: seed mapping (merges sponsor renames: NatWest/Vitality Blast -> T20 Blast).
-- International: rule-based buckets (hundreds of event names, mostly bilateral series).
-- T20, one-day (ODI/ODM) and multi-day (Test/MDM) are separate competitions: the key includes match_format.
with m as (
    select match_id, event_name, team_type, gender, match_format, match_type
    from {{ ref('stg_cricsheet__matches') }}
),

mapped as (
    select
        m.match_id,
        m.event_name,
        m.team_type,
        m.gender,
        m.match_format,
        case
            when m.team_type = 'club' and m.match_format = 'odi'
                then coalesce(c.competition_name, m.event_name, 'Other club one-day')
            when m.team_type = 'club' and m.match_format = 'test'
                then coalesce(c.competition_name, m.event_name, 'Other first-class')
            when m.team_type = 'club' then coalesce(c.competition_name, m.event_name, 'Other club T20')
            when m.match_format = 'test' then case
                when m.event_name ilike '%intercontinental%'                   then 'Intercontinental Cup'
                when m.match_type = 'Test'                                     then 'Test matches'
                else 'Other first-class internationals'
            end
            when m.match_format = 'odi' then case
                when m.event_name ilike '%qualif%' or m.event_name ilike '%region%'
                     or m.event_name ilike '%world cricket league%' or m.event_name ilike '%league 2%'
                     or m.event_name ilike '%challenge league%'                then 'ODI World Cup Qualifiers'
                when m.event_name ilike '%world cup%'                          then 'ODI World Cup'
                when m.event_name ilike '%champions trophy%'                   then 'Champions Trophy'
                when m.event_name ilike '%women''s championship%'              then 'ICC Women''s Championship'
                when m.event_name ilike '%asia cup%'                           then 'Asia Cup'
                else 'Other ODIs'
            end
            when m.event_name ilike '%qualif%' or m.event_name ilike '%region%'
                 or m.event_name ilike '%world cricket league%'            then 'T20 World Cup Qualifiers'
            when regexp_matches(coalesce(m.event_name, ''), '(T20 World Cup|World Twenty20|World T20)')
                                                                           then 'T20 World Cup'
            when m.event_name ilike '%asia cup%'                           then 'Asia Cup'
            else 'Other T20 Internationals'
        end as competition_name,
        case
            when m.team_type = 'club' then c.short_name
        end as seed_short_name
    from m
    left join {{ ref('competitions') }} c on c.event_name = m.event_name
)

select
    match_id,
    event_name,
    team_type                                                   as competition_type,
    gender,
    match_format,
    competition_name,
    coalesce(
        seed_short_name,
        case competition_name
            when 'T20 World Cup' then 'T20 WC'
            when 'T20 World Cup Qualifiers' then 'T20 WC Q'
            when 'Asia Cup' then 'Asia Cup'
            when 'Other T20 Internationals' then 'T20I'
            when 'ODI World Cup' then 'ODI WC'
            when 'ODI World Cup Qualifiers' then 'ODI WC Q'
            when 'Champions Trophy' then 'CT'
            when 'ICC Women''s Championship' then 'IWC'
            when 'Other ODIs' then 'ODI'
            when 'Test matches' then 'Test'
            when 'Intercontinental Cup' then 'I-Cup'
            when 'Other first-class internationals' then 'FC Intl'
        end,
        competition_name
    )                                                           as competition_short_name,
    {{ skey(['gender', 'match_format', 'competition_name']) }}  as competition_key
from mapped
