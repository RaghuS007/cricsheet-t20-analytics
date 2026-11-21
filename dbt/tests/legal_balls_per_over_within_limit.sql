-- No over should contain more legal balls than balls_per_over, unless Cricsheet flags the
-- innings as having a miscounted over (umpire error, which is part of the official record).
{{ config(severity='error', error_if='>20', warn_if='>0') }}

with per_over as (
    select match_key, innings_no, over_number, count(*) filter (where is_legal_ball) as legal_balls
    from {{ ref('fact_delivery') }}
    group by all
)

select p.*, fi.balls_per_over
from per_over p
join {{ ref('fact_innings') }} fi using (match_key, innings_no)
where p.legal_balls > fi.balls_per_over
  and not fi.has_miscounted_overs
