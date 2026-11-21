-- names.csv: alternative spellings per person.
select
    identifier as person_id,
    name       as alt_name
from {{ source('raw', 'names_registry') }}
