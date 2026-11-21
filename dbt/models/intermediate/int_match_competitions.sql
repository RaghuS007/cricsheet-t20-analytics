-- Map Cricsheet event names to analysable competitions, one row per match.
-- Club: seed mapping (merges sponsor renames: NatWest/Vitality Blast -> T20 Blast).
-- International: rule-based buckets (hundreds of event names, mostly bilateral series).
with m as (
    select match_id, event_name, team_type, gender
    from {{ ref('stg_cricsheet__matches') }}
),

mapped as (
    select
        m.match_id,
        m.event_name,
        m.team_type,
        m.gender,
        case
            when m.team_type = 'club' then coalesce(c.competition_name, m.event_name, 'Other club T20')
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
    competition_name,
    coalesce(
        seed_short_name,
        case competition_name
            when 'T20 World Cup' then 'T20 WC'
            when 'T20 World Cup Qualifiers' then 'T20 WC Q'
            when 'Asia Cup' then 'Asia Cup'
            when 'Other T20 Internationals' then 'T20I'
        end,
        competition_name
    )                                                           as competition_short_name,
    {{ skey(['gender', 'competition_name']) }}                  as competition_key
from mapped
