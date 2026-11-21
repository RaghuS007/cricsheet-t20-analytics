-- Distinct teams with franchise lineage (renamed franchises share a franchise_key).
-- Identity is (gender, team_name): "Australia" men and "Australia" women are different teams.
with appearances as (
    select gender, team_type, team1_name as team_name, start_date, season_label, match_id from {{ ref('stg_cricsheet__matches') }}
    union all
    select gender, team_type, team2_name, start_date, season_label, match_id from {{ ref('stg_cricsheet__matches') }}
)

select
    {{ team_key('a.team_name', 'a.gender') }}                 as team_key,
    a.team_name,
    a.gender,
    mode(a.team_type)                                         as team_type,
    coalesce(al.franchise_name, a.team_name)                  as franchise_name,
    {{ skey(['a.gender', 'coalesce(al.franchise_name, a.team_name)']) }} as franchise_key,
    min(a.start_date)                                         as first_match_date,
    max(a.start_date)                                         as last_match_date,
    count(distinct a.match_id)                                as n_matches
from appearances a
left join {{ ref('team_aliases') }} al
    on al.team_name = a.team_name
where a.team_name is not null
group by all
