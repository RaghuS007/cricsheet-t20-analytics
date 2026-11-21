-- Calendar spanning every match date (start .. end of the data, whole years).
with bounds as (
    select
        make_date(year(min(start_date)), 1, 1)  as d0,
        make_date(year(max(end_date)), 12, 31)  as d1
    from {{ ref('stg_cricsheet__matches') }}
),

days as (
    select cast(unnest(generate_series(d0, d1, interval 1 day)) as date) as full_date
    from bounds
)

select
    cast(strftime(full_date, '%Y%m%d') as integer) as date_key,
    full_date,
    year(full_date)                                as year,
    quarter(full_date)                             as quarter,
    month(full_date)                               as month,
    strftime(full_date, '%B')                      as month_name,
    day(full_date)                                 as day_of_month,
    isodow(full_date)                              as day_of_week,      -- 1 = Monday
    strftime(full_date, '%A')                      as day_name,
    isodow(full_date) in (6, 7)                    as is_weekend,
    weekofyear(full_date)                          as iso_week
from days
