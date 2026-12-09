-- The fantasy scoring rules, served to the dashboard (seeds are not in the serving snapshot).
select * from {{ ref('fantasy_rules') }}
