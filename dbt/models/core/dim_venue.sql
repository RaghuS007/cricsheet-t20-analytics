-- One row per (canonical venue name, city). Country and coordinates are added by enrichment (Phase 3).
select
    v.venue_key,
    any_value(v.venue_name)                                     as venue_name,
    any_value(v.venue_city)                                     as city,
    count(*)                                                    as n_matches,
    min(m.start_date)                                           as first_match_date,
    max(m.start_date)                                           as last_match_date,
    list(distinct v.venue_raw order by v.venue_raw)             as raw_name_variants
from {{ ref('int_match_venues') }} v
join {{ ref('stg_cricsheet__matches') }} m using (match_id)
group by v.venue_key
