-- Bowling WPA is minus the change on every ball, so per chase the bowlers' total must equal
-- minus the chase's whole swing (win probability after the last ball - before the first).
with swing as (
    select s.match_key,
           arg_max(w.wp_after, s.over_number * 1000 + s.delivery_seq)
             - arg_min(w.wp_before, s.over_number * 1000 + s.delivery_seq) as swing
    from {{ ref('mart_chase_state') }} s
    join {{ ref('mart_chase_wp') }} w using (delivery_key)
    where w.wp_before is not null
    group by 1
),

bowl as (
    select match_key, sum(wpa) as wpa
    from {{ ref('mart_chase_impact') }}
    where role = 'bowling'
    group by 1
)

select s.match_key, s.swing, b.wpa
from swing s
left join bowl b using (match_key)
where abs(coalesce(b.wpa, 0) + s.swing) > 1e-6
