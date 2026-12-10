"""Small UI helpers shared by pages: KPI rows, chart + table pairs, captions, footer."""

from __future__ import annotations

import contextlib
import math

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from lib import data


def fmt(v, digits: int = 0, suffix: str = "") -> str:
    if v is None or (isinstance(v, float) and math.isnan(v)) or v is pd.NA:
        return "–"
    try:
        return f"{float(v):,.{digits}f}{suffix}"
    except (TypeError, ValueError):
        return str(v)


def born_text(dob, birth_year) -> str:
    """'5 Nov 1988', or just the year when only year precision is known."""
    if dob is not None and not pd.isna(dob):
        return pd.Timestamp(dob).strftime("%d %b %Y")
    if birth_year is not None and not pd.isna(birth_year):
        return str(int(birth_year))
    return "–"


def kpi_row(items: list[tuple[str, str, str | None]]) -> None:
    """items: (label, formatted value, help text)."""
    cols = st.columns(len(items))
    for col, (label, value, help_) in zip(cols, items, strict=True):
        col.metric(label, value, help=help_, border=True)


def chart_with_table(fig: go.Figure, df: pd.DataFrame, *, key: str, title: str | None = None,
                     caption: str | None = None) -> None:
    """Every chart ships with its data as a table: the accessibility relief for low-contrast
    colours, and the way to read exact values without hovering."""
    if title:
        st.markdown(f"**{title}**")
    st.plotly_chart(fig, width="stretch", theme=None, key=key,
                    config={"displayModeBar": False})
    if caption:
        st.caption(caption)
    with st.expander("View data", expanded=False):
        st.dataframe(df, width="stretch", hide_index=True)


def applied_filters_caption(*, uses: set[str]) -> None:
    """Say which global filters apply here, so nobody misreads a page."""
    f = data.current_filters()
    names = {"season": "seasons", "format": "format", "competition": "competition",
             "team": "team", "venue": "venue", "phase": "phase", "gender": "gender"}
    ignored = [names[k] for k in ("team", "venue", "phase") if k not in uses and _is_set(f, k)]
    msg = (f"{f.match_format.upper()} · Seasons {f.seasons[0]}–{f.seasons[1]} · "
           f"{'Men' if f.gender == 'male' else 'Women'}")
    if f.full_members:
        msg += " · Internationals: full members only"
    if ignored:
        msg += f" · Not applied on this page: {', '.join(ignored)}"
    st.caption(msg)


def _is_set(f: data.Filters, k: str) -> bool:
    return {"team": f.franchise is not None, "venue": f.venue_key is not None,
            "phase": f.has_phases and set(f.phases) != set(data.PHASES)}[k]


def empty_state(msg: str = "No data for the current filters. Widen the season range or clear filters.") -> None:
    st.info(msg, icon=":material/filter_alt_off:")


def footer() -> None:
    info: dict = {}
    with contextlib.suppress(Exception):  # the footer must never break a page
        info = data.snapshot_info()
    built = (f"Data through {pd.Timestamp(info['data_through']):%d %b %Y} · "
             f"snapshot {info.get('run_id')}.") if info else ""
    st.divider()
    st.caption(
        "Match data © [Cricsheet](https://cricsheet.org), [Open Data Commons Attribution License]"
        "(https://opendatacommons.org/licenses/by/1-0/). Player attributes: Wikidata (CC0) and "
        "Wikipedia (CC BY-SA), linked per player. Cricsheet [withholds](https://cricsheet.org/withheld-matches) "
        "every match involving Afghanistan men and the Afghanistan Premier League, so these are absent. " + built
    )
