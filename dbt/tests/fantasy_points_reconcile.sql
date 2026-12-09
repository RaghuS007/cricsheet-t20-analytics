-- Fantasy inputs match the source marts: per T20 match, runs and wickets in mart_fantasy_points equal
-- mart_batting_innings / mart_bowling_innings (so nobody who batted or bowled is missing from the XI).
with fp as (select match_key, sum(runs) as runs, sum(wickets) as wickets from {{ ref('mart_fantasy_points') }} group by 1),
b as (select match_key, sum(runs) as runs from {{ ref('mart_batting_innings') }} where match_format = 't20' group by 1),
w as (select match_key, sum(wickets) as wickets from {{ ref('mart_bowling_innings') }} where match_format = 't20' group by 1)
select fp.match_key, fp.runs, b.runs, fp.wickets, w.wickets
from fp left join b using (match_key) left join w using (match_key)
where fp.runs <> coalesce(b.runs, 0) or fp.wickets <> coalesce(w.wickets, 0)
