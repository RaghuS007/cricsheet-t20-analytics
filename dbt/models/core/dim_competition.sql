select
    competition_key,
    competition_name,
    competition_short_name,
    competition_type,
    gender,
    count(*)                         as n_matches,
    list(distinct event_name order by event_name) filter (where event_name is not null) as event_names
from {{ ref('int_match_competitions') }}
group by all
