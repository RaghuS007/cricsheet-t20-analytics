-- innings[].powerplays: from/to are in "over.ball" notation with 0-based overs
-- (0.1 = first ball of over 1; 5.6 = last ball of over 6; 5.7 = an extra ball in over 6).
with pp as (
    select
        match_id,
        innings_no,
        unnest(powerplays)                 as p,
        generate_subscripts(powerplays, 1) as powerplay_seq
    from {{ ref('stg_cricsheet__innings') }}
    where powerplays is not null
)

select
    match_id,
    innings_no,
    powerplay_seq,
    p.type                                as powerplay_type,
    p."from"                              as from_notation,
    p."to"                                as to_notation,
    cast(floor(p."from") as integer) + 1  as from_over_number,   -- 1-based
    cast(floor(p."to") as integer) + 1    as to_over_number      -- 1-based, inclusive
from pp
