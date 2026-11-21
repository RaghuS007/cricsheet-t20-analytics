-- The recorded result margin must agree with the ball-by-ball totals:
--   won by N runs    -> first-innings runs - second-innings runs = N
--   won by N wickets -> chasing side reached the target
-- (wicket margins are not compared to 10 - wickets because teams can field fewer than 11
-- and retirements complicate it). Non-DLS, two-innings matches only.
{{ config(severity='error', error_if='>50', warn_if='>0') }}

select match_key, decided_by, win_by_runs, win_by_wickets, inn1_runs, inn2_runs, target_runs
from {{ ref('fact_match') }}
where n_regulation_innings = 2
  and not is_dls
  and (
        (decided_by = 'runs' and win_by_runs <> inn1_runs - inn2_runs)
     or (decided_by = 'wickets' and inn2_runs < coalesce(target_runs, inn1_runs + 1))
  )
