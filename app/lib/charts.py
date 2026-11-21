"""Chart styling and helpers (Plotly).

Colour follows the data-viz method:
  * categorical slots in FIXED order: phases are always powerplay = slot 1, middle = slot 2,
    death = slot 3; head-to-head is team A = slot 1, team B = slot 2. A filter never
    repaints a series. The 3-slot set was validated (CVD + normal vision) in light and dark mode.
  * magnitude -> one hue (blue), light to dark; never a rainbow.
  * emphasis -> one accent + recessive gray for context.
  * never two y-axes: two measures -> two charts.
Light-mode aqua sits below 3:1 contrast, so every chart has a legend or direct labels AND a
table view (ui.chart_with_table).
"""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

LIGHT = {
    "surface": "#fcfcfb", "ink": "#0b0b0b", "ink2": "#52514e", "muted": "#898781",
    "grid": "#e1e0d9", "axis": "#c3c2b7", "context": "#c3c2b7",
    "series": ["#2a78d6", "#eb6834", "#1baf7a"],
    "seq": ["#cde2fb", "#9ec5f4", "#6da7ec", "#3987e5", "#256abf", "#184f95", "#0d366b"],
}
DARK = {
    "surface": "#1a1a19", "ink": "#f0efec", "ink2": "#c3c2b7", "muted": "#898781",
    "grid": "#2c2c2a", "axis": "#383835", "context": "#4a4a46",
    "series": ["#3987e5", "#d95926", "#199e70"],
    "seq": ["#0d366b", "#184f95", "#256abf", "#3987e5", "#6da7ec", "#9ec5f4", "#cde2fb"],
}
PHASE_ORDER = ["powerplay", "middle", "death"]
PHASE_LABEL = {"powerplay": "Powerplay", "middle": "Middle", "death": "Death"}


def tokens() -> dict:
    mode = None
    try:
        mode = st.context.theme.type  # Streamlit >= 1.46
    except Exception:  # noqa: BLE001 - older Streamlit / bare test runs
        mode = None
    return DARK if mode == "dark" else LIGHT


def phase_colors() -> dict[str, str]:
    s = tokens()["series"]
    return {PHASE_LABEL[p]: s[i] for i, p in enumerate(PHASE_ORDER)}


def _style(fig: go.Figure, *, height: int, ytitle: str | None, xtitle: str | None,
           legend: bool) -> go.Figure:
    t = tokens()
    fig.update_layout(
        height=height,
        margin=dict(l=8, r=40, t=36 if legend else 16, b=8),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(color=t["ink2"], size=13),
        hoverlabel=dict(bgcolor=t["surface"], bordercolor=t["axis"], font=dict(color=t["ink"])),
        showlegend=legend,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0, title_text=""),
        bargap=0.3,
        barcornerradius=4,
    )
    # automargin: Plotly grows the margins to fit tick labels and titles (tight fixed margins
    # clip them: found by looking at the rendered page, not by any test).
    fig.update_xaxes(title_text=xtitle, showgrid=False, linecolor=t["axis"], tickcolor=t["axis"],
                     zeroline=False, color=t["muted"], automargin=True, title_standoff=8)
    fig.update_yaxes(title_text=ytitle, gridcolor=t["grid"], gridwidth=1, griddash="solid",
                     zeroline=False, linecolor=t["axis"], color=t["muted"], automargin=True,
                     title_standoff=10)
    return fig


def ranked_bars(df: pd.DataFrame, *, label: str, value: str, hover: list[str] | None = None,
                value_fmt: str = ",.0f", height: int | None = None, highlight: str | None = None
                ) -> go.Figure:
    """Horizontal ranked bars, largest on top, one hue (identity is the axis label).
    `highlight` = a label to emphasise; the rest go to the context gray."""
    t = tokens()
    d = df.sort_values(value, ascending=True)
    colors = [t["series"][0] if (highlight is None or lab == highlight) else t["context"]
              for lab in d[label]]
    custom = d[hover].to_numpy() if hover else None
    tmpl = f"<b>%{{y}}</b><br>{value}: %{{x:{value_fmt}}}"
    if hover:
        tmpl += "".join(f"<br>{h}: %{{customdata[{i}]}}" for i, h in enumerate(hover))
    fig = go.Figure(go.Bar(
        x=d[value], y=d[label], orientation="h", marker_color=colors,
        text=d[value], texttemplate=f"%{{x:{value_fmt}}}", textposition="outside",
        cliponaxis=False, customdata=custom, hovertemplate=tmpl + "<extra></extra>",
    ))
    fig = _style(fig, height=height or max(220, 28 * len(d) + 40), ytitle=None, xtitle=None, legend=False)
    fig.update_xaxes(showticklabels=False, showgrid=False)
    fig.update_yaxes(gridcolor="rgba(0,0,0,0)", color=t["ink2"])
    return fig


def columns(df: pd.DataFrame, *, x: str, y: str, ytitle: str, value_fmt: str = ",.0f",
            height: int = 320, xtitle: str | None = None) -> go.Figure:
    """Single-series columns (magnitude over an ordered x), one hue."""
    t = tokens()
    fig = go.Figure(go.Bar(
        x=df[x], y=df[y], marker_color=t["series"][0],
        hovertemplate=f"%{{x}}<br>{ytitle}: %{{y:{value_fmt}}}<extra></extra>"))
    return _style(fig, height=height, ytitle=ytitle, xtitle=xtitle, legend=False)


def lines(df: pd.DataFrame, *, x: str, y: str, ytitle: str, series: str | None = None,
          color_map: dict[str, str] | None = None, order: list[str] | None = None,
          value_fmt: str = ",.2f", height: int = 320, xtitle: str | None = None) -> go.Figure:
    """Line chart; >1 series gets a legend AND an end-of-line direct label (<= 3 series)."""
    t = tokens()
    fig = go.Figure()
    if series is None:
        fig.add_trace(go.Scatter(x=df[x], y=df[y], mode="lines+markers", name=ytitle,
                                 line=dict(width=2, color=t["series"][0]), marker=dict(size=8),
                                 hovertemplate=f"%{{x}}: %{{y:{value_fmt}}}<extra></extra>"))
        legend = False
    else:
        names = order or sorted(df[series].dropna().unique())
        for i, name in enumerate(names):
            d = df[df[series] == name].sort_values(x)
            if d.empty:
                continue
            color = (color_map or {}).get(name, t["series"][i % len(t["series"])])
            fig.add_trace(go.Scatter(x=d[x], y=d[y], mode="lines+markers", name=name,
                                     line=dict(width=2, color=color), marker=dict(size=8),
                                     hovertemplate=f"{name}: %{{y:{value_fmt}}}<extra></extra>"))
            if len(names) <= 3:  # direct label at the line end
                last = d.iloc[-1]
                fig.add_annotation(x=last[x], y=last[y], text=name, showarrow=False,
                                   xanchor="left", xshift=8, font=dict(color=t["ink2"], size=12))
        legend = True
    fig = _style(fig, height=height, ytitle=ytitle, xtitle=xtitle, legend=legend)
    fig.update_layout(hovermode="x unified")
    return fig


def grouped_bars(df: pd.DataFrame, *, x: str, y: str, series: str, ytitle: str,
                 color_map: dict[str, str], order: list[str], value_fmt: str = ",.1f",
                 height: int = 320) -> go.Figure:
    fig = go.Figure()
    for name in order:
        d = df[df[series] == name]
        if d.empty:
            continue
        fig.add_trace(go.Bar(x=d[x], y=d[y], name=name, marker_color=color_map[name],
                             hovertemplate=f"{name}<br>%{{x}}: %{{y:{value_fmt}}}<extra></extra>"))
    fig = _style(fig, height=height, ytitle=ytitle, xtitle=None, legend=True)
    fig.update_layout(barmode="group", bargroupgap=0.08)
    return fig


def phase_bars(df: pd.DataFrame, *, y: str, ytitle: str, value_fmt: str = ",.1f",
               height: int = 280) -> go.Figure:
    """One bar per phase, in the fixed phase colours, value printed on the bar (3 bars only)."""
    cmap = phase_colors()
    d = df.assign(_p=df["phase"].map(PHASE_LABEL)).set_index("_p").reindex(
        [PHASE_LABEL[p] for p in PHASE_ORDER]).dropna(subset=[y]).reset_index()
    fig = go.Figure(go.Bar(
        x=d["_p"], y=d[y], marker_color=[cmap[p] for p in d["_p"]],
        text=d[y], texttemplate=f"%{{y:{value_fmt}}}", textposition="outside", cliponaxis=False,
        hovertemplate=f"%{{x}}<br>{ytitle}: %{{y:{value_fmt}}}<extra></extra>"))
    return _style(fig, height=height, ytitle=ytitle, xtitle=None, legend=False)


def heatmap(df: pd.DataFrame, *, x: str, y: str, z: str, ztitle: str, value_fmt: str = ".2f",
            height: int | None = None) -> go.Figure:
    """Sequential one-hue heatmap (magnitude)."""
    t = tokens()
    grid = df.pivot(index=y, columns=x, values=z)
    scale = [[i / (len(t["seq"]) - 1), c] for i, c in enumerate(t["seq"])]
    fig = go.Figure(go.Heatmap(
        z=grid.values, x=[str(c) for c in grid.columns], y=list(grid.index), colorscale=scale,
        xgap=2, ygap=2, colorbar=dict(title=ztitle, thickness=10),
        hovertemplate=f"%{{y}} · %{{x}}<br>{ztitle}: %{{z:{value_fmt}}}<extra></extra>"))
    fig = _style(fig, height=height or max(260, 26 * len(grid.index) + 80), ytitle=None,
                 xtitle=None, legend=False)
    fig.update_yaxes(autorange="reversed", gridcolor="rgba(0,0,0,0)")
    return fig
