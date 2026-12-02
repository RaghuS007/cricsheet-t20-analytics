{#- Text normalisation shared by staging models (mirrors src/cricket/enrich/normalize.py). -#}

{# lower-case, non-breaking spaces and newlines collapsed to single spaces, trimmed #}
{% macro norm_text(col) -%}
    nullif(lower(trim(regexp_replace({{ col }}, '[[:space:]\x{00A0}]+', ' ', 'g'))), '')
{%- endmacro %}

{# 'Right-hand bat' / 'Left Handed Bat' -> right | left; anything else -> null #}
{% macro norm_batting_hand(col) -%}
    case
        when {{ norm_text(col) }} like '%left%' and {{ norm_text(col) }} not like '%right%' then 'left'
        when {{ norm_text(col) }} like '%right%' and {{ norm_text(col) }} not like '%left%' then 'right'
    end
{%- endmacro %}

{# free-text role -> batter | bowler | all-rounder | wicket-keeper #}
{% macro norm_role(col) -%}
    case
        when regexp_matches({{ norm_text(col) }}, 'wicket|keeper|\bwk\b') then 'wicket-keeper'
        when regexp_matches({{ norm_text(col) }}, 'all[- ]?rounder') then 'all-rounder'
        when regexp_matches({{ norm_text(col) }}, 'bowler|bowling') then 'bowler'
        when regexp_matches({{ norm_text(col) }}, 'batter|batsman|batswoman|batting|opening|top[- ]order|middle[- ]order') then 'batter'
    end
{%- endmacro %}

{% macro norm_role_detail(col) -%}
    case
        when regexp_matches({{ norm_text(col) }}, 'wicket|keeper|\bwk\b')
            then case when {{ norm_text(col) }} like '%bat%' then 'wicket-keeper batter' else 'wicket-keeper' end
        when regexp_matches({{ norm_text(col) }}, 'all[- ]?rounder')
            then case when {{ norm_text(col) }} like '%bowling%' then 'bowling all-rounder'
                      when {{ norm_text(col) }} like '%batting%' then 'batting all-rounder'
                      else 'all-rounder' end
        else {{ norm_role(col) }}
    end
{%- endmacro %}
