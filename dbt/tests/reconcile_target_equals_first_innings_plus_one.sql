-- Independent check against a number Cricsheet records separately from the balls: the
-- chasing side's target must equal first-innings runs + 1. Only full-length, non-DLS chases are
-- checked (a rain-shortened chase can carry a revised target even with no DLS outcome method).
-- Warn on a handful (upstream data issues); error if widespread (likely a modelling bug).
{{ config(severity='error', error_if='>50', warn_if='>0') }}

select fm.match_key, fm.inn1_runs, fm.target_runs, fm.target_overs, dm.scheduled_overs
from {{ ref('fact_match') }} fm
join {{ ref('dim_match') }} dm using (match_key)
where fm.n_regulation_innings = 2
  and fm.target_runs is not null
  and not fm.is_dls
  and fm.target_overs = dm.scheduled_overs
  and fm.target_runs <> fm.inn1_runs + 1
