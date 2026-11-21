-- Seasons as Cricsheet labels them: "2024" (calendar) or "2023/24" (southern-hemisphere split).
select
    season_label                                               as season_key,
    season_label,
    cast(left(season_label, 4) as integer)                     as season_start_year,
    case when contains(season_label, '/')
         then cast(left(season_label, 4) as integer) + 1
         else cast(left(season_label, 4) as integer) end       as season_end_year,
    contains(season_label, '/')                                as is_split_season,
    count(*)                                                   as n_matches,
    min(start_date)                                            as first_match_date,
    max(start_date)                                            as last_match_date
from {{ ref('stg_cricsheet__matches') }}
group by season_label
