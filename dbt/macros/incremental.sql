{#- Incremental builds of the per-match models that parse raw JSON (and fact_delivery).

    A normal run processes only matches whose raw row changed since the table was last built:
    the watermark is the newest source_updated_at already in the table. delete+insert on the
    match key replaces a changed match's rows; the post-hook drops matches Cricsheet removed.
    `cricket transform` runs a full rebuild instead when dbt code or seeds changed, weekly, or
    when asked (--full-refresh), so logic changes always reach old matches. -#}

{% macro changed_since_last_build(column='updated_at') -%}
  {%- if is_incremental() %}
      and {{ column }} > (select coalesce(max(source_updated_at), timestamp '1900-01-01') from {{ this }})
  {%- endif %}
{%- endmacro %}

{% macro delete_removed_matches(key='match_id') -%}
  delete from {{ this }} where {{ key }} in (
      select match_id from {{ source('raw', 'match_json') }} where removed_from_source_at is not null)
{%- endmacro %}

{#- Full rebuild of the JSON-parsing models in groups, so memory stays bounded. DuckDB parses
    2,048 rows per chunk; 2,048 Test matches (~600 KB of JSON each) do not fit in memory_limit.
    Filtering to one hash group makes chunks sparse. The model's own SQL builds group 0; the
    post-hook appends the other groups one statement at a time (a UNION ALL would run them
    concurrently). Incremental runs only touch changed matches and are not split. -#}
{% macro full_rebuild_group(key='match_id') -%}
  {%- if not is_incremental() %}
      and hash({{ key }}) % {{ var('parse_groups') }} = 0
  {%- endif %}
{%- endmacro %}

{% macro parse_remaining_groups(key='match_id') -%}
  {#- Hooks are also rendered while compiling, before compiled_code exists: render nothing then. -#}
  {%- set code = model.get('compiled_code') -%}
  {%- if code and not is_incremental() -%}
    {%- set first = 'hash(' ~ key ~ ') % ' ~ var('parse_groups') ~ ' = 0' -%}
    {%- if code.count(first) != 1 -%}
      {{ exceptions.raise_compiler_error("parse_remaining_groups: expected one '" ~ first ~ "' in " ~ this) }}
    {%- endif -%}
    {%- for g in range(1, var('parse_groups')) %}
      insert into {{ this }} {{ code.replace(first, 'hash(' ~ key ~ ') % ' ~ var('parse_groups') ~ ' = ' ~ g) }};
    {%- endfor -%}
  {%- endif -%}
{%- endmacro %}
