-- Grain: one row per delivery with a DRS review recorded by Cricsheet.
--   decision 'upheld' = the review succeeded and the on-field decision was overturned (checked:
--   every upheld review by the fielding side has a wicket on the ball, every upheld review by the
--   batting side has none); 'struck down' = the on-field decision stood.
--   umpire = the on-field umpire whose decision was reviewed; matched to the match's officials
--   for a registry id (98% of reviews).
with r as (
    select match_id, innings_no, over_number, delivery_seq, review
    from {{ ref('stg_cricsheet__deliveries') }}
    where review is not null
),

ump as (
    select distinct match_id, official_name, official_id
    from {{ ref('stg_cricsheet__officials') }}
    where official_role = 'umpires'
)

select
    r.match_id                                  as match_key,
    r.innings_no,
    r.over_number,
    r.delivery_seq,
    r.review.by                                 as review_by_name,
    r.review.batter                             as batter_name,
    r.review.umpire                             as umpire_name,
    coalesce(u.official_id, r.review.umpire)    as umpire_key,
    r.review.decision                           as decision,
    r.review.decision = 'upheld'                as is_overturned,
    r.review.umpires_call                       as is_umpires_call
from r
left join ump u on u.match_id = r.match_id and u.official_name = r.review.umpire
