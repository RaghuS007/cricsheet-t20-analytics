-- Every staged delivery must land in fact_delivery exactly once (no fan-out from joins,
-- no rows dropped by an inner join to a dimension).
select s.n as staging_rows, f.n as fact_rows
from (select count(*) as n from {{ ref('stg_cricsheet__deliveries') }}) s,
     (select count(*) as n from {{ ref('fact_delivery') }}) f
where s.n <> f.n
