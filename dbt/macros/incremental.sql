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
