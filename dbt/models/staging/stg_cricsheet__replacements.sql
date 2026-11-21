-- Player replacements recorded on deliveries:
--   kind = 'match': a player swapped into the match (impact_player, concussion_substitute, supersub)
--   kind = 'role' : a role change within play (bowler finishing an injured bowler's over, runner, ...)
with d as (
    select match_id, innings_no, over_number, delivery_seq, replacements
    from {{ ref('stg_cricsheet__deliveries') }}
    where replacements is not null
),

match_repl as (
    select match_id, innings_no, over_number, delivery_seq,
           unnest(replacements.match) as r
    from d
    where replacements.match is not null
),

role_repl as (
    select match_id, innings_no, over_number, delivery_seq,
           unnest(replacements.role) as r
    from d
    where replacements.role is not null
)

select match_id, innings_no, over_number, delivery_seq,
       'match' as replacement_kind, r."in" as player_in_name, r."out" as player_out_name,
       r.team as team_name, null::varchar as role, r.reason as reason
from match_repl
union all
select match_id, innings_no, over_number, delivery_seq,
       'role', r."in", r."out", null::varchar, r.role, r.reason
from role_repl
