{#-
  Export every table in the marts schema (plus core dims/facts if include_core) to Parquet.
  Usage (from dbt/):
    dbt run-operation export_parquet --args "{out_dir: '../data/exports/parquet', include_core: true}"
  Files are written with ZSTD compression, one file per table, overwriting the previous export.
-#}
{% macro export_parquet(out_dir='../data/exports/parquet', include_core=true) %}
  {% set schemas = ['marts'] + (['core'] if include_core else []) %}
  {% set q %}
    select table_schema, table_name
    from information_schema.tables
    where table_schema in ({% for s in schemas %}'{{ s }}'{% if not loop.last %}, {% endif %}{% endfor %})
      and table_type = 'BASE TABLE'
    order by 1, 2
  {% endset %}
  {% set rows = run_query(q).rows %}
  {% for r in rows %}
    {% set path = out_dir ~ '/' ~ r[0] ~ '/' ~ r[1] ~ '.parquet' %}
    {% do run_query("COPY " ~ r[0] ~ "." ~ r[1] ~ " TO '" ~ path ~ "' (FORMAT parquet, COMPRESSION zstd)") %}
    {{ log("exported " ~ r[0] ~ "." ~ r[1] ~ " -> " ~ path, info=true) }}
  {% endfor %}
{% endmacro %}
