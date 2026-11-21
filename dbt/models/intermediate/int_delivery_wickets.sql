-- Wicket events rolled up to the delivery grain, with the dismissal semantics from
-- seeds/dismissal_kinds.csv:
--   is_batter_dismissal : counts as "out" for the batter and as a team wicket
--                         (retired hurt / retired not out do NOT; retired out DOES)
--   is_bowler_wicket    : credited to the bowler (bowled, caught, lbw, stumped, c&b, hit wicket)
select
    w.match_id,
    w.innings_no,
    w.over_number,
    w.delivery_seq,
    count(*)                                                     as n_wicket_events,
    count(*) filter (where k.is_batter_dismissal)                as n_dismissals,
    count(*) filter (where k.is_bowler_wicket)                   as n_bowler_wickets,
    bool_or(w.is_striker_out and coalesce(k.is_batter_dismissal, false)) as is_striker_dismissed,
    arg_min(w.player_out_name, w.wicket_seq)                     as first_player_out_name,
    arg_min(w.dismissal_kind, w.wicket_seq)                      as first_dismissal_kind
from {{ ref('stg_cricsheet__wickets') }} w
left join {{ ref('dismissal_kinds') }} k using (dismissal_kind)
group by all
