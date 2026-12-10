-- Grain: one row per fielder named on a dismissal (wicket x fielder). fact_wicket keeps only the
-- first fielder; a run-out often names two or three (e.g. the thrower and the keeper), and each is
-- credited here. Caught-and-bowled names no fielder (the bowler takes it: see mart_fielding).
-- Cricsheet records completed dismissals only: no drops, misfields or missed run-outs.
with f as (
    select match_id, innings_no, over_number, delivery_seq, wicket_seq, dismissal_kind, n_fielders,
           unnest(fielders) as fl
    from {{ ref('stg_cricsheet__wickets') }}
    where n_fielders > 0
)

select
    f.match_id                                  as match_key,
    f.innings_no,
    f.over_number,
    f.delivery_seq,
    f.wicket_seq,
    f.dismissal_kind,
    f.n_fielders,
    f.fl.name                                   as fielder_name,
    mp.person_id                                as fielder_key,
    coalesce(f.fl.substitute, false)            as is_substitute
from f
left join {{ ref('stg_cricsheet__match_people') }} mp
    on mp.match_id = f.match_id and mp.person_name = f.fl.name
