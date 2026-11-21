-- people.csv: one row per Cricsheet person, with every external key column Cricsheet provides.
-- `* exclude` keeps future key_* columns flowing through without a model change.
select
    identifier as person_id,
    * exclude (identifier, source_file, source_sha256, loaded_at)
from {{ source('raw', 'people_registry') }}
