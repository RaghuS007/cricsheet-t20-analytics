-- Grain: on-field umpire x match. LBWs given in the match (by either umpire: Cricsheet does not say
-- which end), against what the average match in the same gender x format x competition x season
-- would produce from the same number of legal balls; and reviews of this umpire's decisions.
-- Super overs excluded.
with balls as (
    select match_key,
           count(*) filter (where is_legal_ball)            as legal_balls,
           count(*) filter (where dismissal_kind = 'lbw')   as lbw,
           count(*) filter (where has_review) > 0           as has_reviews
    from {{ ref('fact_delivery') }}
    where not is_super_over
    group by 1
),

ctx as (
    select b.*, m.gender, m.match_format, m.competition_key, m.season_key,
           b.legal_balls * sum(b.lbw) over c / nullif(sum(b.legal_balls) over c, 0) as exp_lbw
    from balls b
    join {{ ref('mart_match_context') }} m on m.match_key = b.match_key
    window c as (partition by m.gender, m.match_format, m.competition_key, m.season_key)
),

rv as (
    select match_key, umpire_key, count(*) filter (where decision <> 'technical failure') as reviews,
           count(*) filter (where is_overturned) as overturned
    from {{ ref('int_review') }}
    group by all
)

select
    u.umpire_key,
    u.umpire_name,
    u.match_key,
    c.legal_balls,
    c.lbw,
    c.exp_lbw,
    c.has_reviews,
    coalesce(rv.reviews, 0)                     as reviews,
    coalesce(rv.overturned, 0)                  as overturned
from {{ ref('int_match_umpire') }} u
join ctx c on c.match_key = u.match_key
left join rv on rv.match_key = u.match_key and rv.umpire_key = u.umpire_key
