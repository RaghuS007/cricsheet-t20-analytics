-- Venue normalisation, one row per match.
--   "M.Chinnaswamy Stadium, Bangalore" / "M Chinnaswamy Stadium, Bengaluru" -> one venue.
-- Identity = (canonical name, city), because names are NOT unique: there are six different
-- "The County Ground"s (Derby, Hove, Taunton, ...) and two "University Oval"s.
-- Steps:
--   1. strip dots, collapse spaces; base name = text before the first comma
--   2. rename seed (Feroz Shah Kotla -> Arun Jaitley Stadium, ...)
--   3. city = info.city, else the venue string's last comma part
--   4. city alias seed: venue-specific rows first ("Trinidad" means a different city for
--      each ground), then global rows (Bangalore -> Bengaluru)
--   5. a missing city takes the venue name's most common city
with m as (
    select match_id, venue_raw, city_raw
    from {{ ref('stg_cricsheet__matches') }}
),

parts as (
    select
        *,
        trim(split_part(venue_clean, ',', 1)) as venue_base,
        case when contains(venue_clean, ',')
             then nullif(trim(list_last(string_split(venue_clean, ','))), '') end as city_from_venue
    from (
        select *, trim(regexp_replace(regexp_replace(venue_raw, '\.', ' ', 'g'), '\s+', ' ', 'g')) as venue_clean
        from m
    )
),

named as (
    select
        p.*,
        coalesce(va.venue_name, p.venue_base)       as venue_name,
        coalesce(p.city_raw, p.city_from_venue)     as city0
    from parts p
    left join {{ ref('venue_aliases') }} va on lower(va.venue_base) = lower(p.venue_base)
),

resolved as (
    select
        n.match_id,
        n.venue_raw,
        n.venue_name,
        coalesce(vs.city_name, g.city_name, n.city0) as match_city
    from named n
    left join {{ ref('city_aliases') }} vs
        on vs.venue_name = n.venue_name and vs.city = n.city0
    left join {{ ref('city_aliases') }} g
        on g.venue_name is null and g.city = n.city0
),

filled as (
    select
        *,
        coalesce(match_city, mode(match_city) over (partition by venue_name)) as venue_city
    from resolved
)

select
    match_id,
    venue_raw,
    venue_name,
    venue_city,
    match_city,
    {{ skey(['lower(venue_name)', "lower(coalesce(venue_city, ''))"]) }} as venue_key
from filled
