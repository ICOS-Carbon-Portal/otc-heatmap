"""
OTC KPI Dashboard — Dash application.

Run:
    python app.py            # development
    gunicorn app:server      # production
"""

import logging
import os
import textwrap
from html import escape as html_escape

import pandas as pd
import numpy as np
import plotly.graph_objects as go

from dash import Dash, dcc, html, Input, Output, callback, ctx
from urllib.parse import parse_qs, urlparse

from config import COLORMAPS, DEFAULT_N_MONTHS, DEFAULT_CMAP, DESCRIPTION
from data_fetch import load_data

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(name)s — %(message)s",
)
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# App init
# ---------------------------------------------------------------------------
app = Dash(
    __name__,
    title="OTC KPI Dashboard",
    update_title="Loading…",
)
server = app.server  # exposed for gunicorn

# ---------------------------------------------------------------------------
# Row geometry (y-axis units). Each station gets a main row with the Level-2
# heatmap cells and, below it, a narrower sub-row ("lane") holding the NRT
# coverage bar and station-event bars.
# ---------------------------------------------------------------------------
ROW_MAIN_H = 1.0
ROW_SUB_H = 0.5
ROW_PITCH = ROW_MAIN_H + ROW_SUB_H
PX_PER_ROW_UNIT = 36  # figure height per y-unit (the old one-row-per-station height)

NRT_BAR_WIDTH = 0.26
EVENT_BAR_WIDTH = 0.34
EVENT_COLOR = "rgba(230,120,0,0.9)"
EVENT_FILL = "rgba(255,179,0,0.30)"


def _wrap(text: str, width: int = 60) -> str:
    """HTML-escape and wrap free text for a Plotly hover label."""
    return "<br>".join(textwrap.wrap(html_escape(text), width))

# ---------------------------------------------------------------------------
# Fetch data at startup
# ---------------------------------------------------------------------------
# Only run the expensive data load in the actual server process.
# When debug=True, Werkzeug spawns a watcher (parent) + server (child).
# WERKZEUG_RUN_MAIN="true" is set only in the child — skip loading in the parent
# to avoid fetching data twice on startup.
if os.environ.get("WERKZEUG_RUN_MAIN") == "true" or os.environ.get("DASH_DEBUG", "false").lower() != "true":
    logger.info("Initial data load …")
    _data = load_data()
    _kpi_pct = _data["kpi_pct"]
    ALL_MONTHS = list(_kpi_pct.columns)
    N_MONTHS_TOTAL = len(ALL_MONTHS)
else:
    _data = None
    _kpi_pct = None
    ALL_MONTHS = []
    N_MONTHS_TOTAL = 0

# ---------------------------------------------------------------------------
# Layout
# ---------------------------------------------------------------------------
app.layout = html.Div([

    dcc.Location(id="url", refresh=False),

    html.H1("OTC KPI Dashboard", style={"textAlign": "center", "marginTop": 20}),

    html.P(
        "",
        id="last-refreshed",
        style={"textAlign": "center", "color": "#666", "fontSize": 13},
    ),

    # Controls
    html.Div([
        html.Div([
            html.Span("Last", style={"fontWeight": "bold"}),
            dcc.Input(
                id="n-months",
                type="number",
                min=1, max=N_MONTHS_TOTAL,
                value=DEFAULT_N_MONTHS,
                debounce=True,
                style={"width": 70, "margin": "0 8px"},
            ),
            html.Span("months", style={"fontWeight": "bold"}),
        ], style={"display": "inline-flex", "alignItems": "center", "marginRight": 30}),

        html.Div([
            html.Label("Colour map:", style={"fontWeight": "bold"}),
            dcc.Dropdown(
                id="cmap",
                options=[{"label": c, "value": c} for c in COLORMAPS],
                value=DEFAULT_CMAP,
                clearable=False,
                style={"width": 160, "display": "inline-block", "marginLeft": 8,
                        "verticalAlign": "middle"},
            ),
        ], style={"display": "inline-block"}),

        html.Div([
            html.Button(
                "Refresh Data",
                id="refresh-btn",
                n_clicks=0,
                style={"marginLeft": 30, "verticalAlign": "middle"},
            ),
        ], style={"display": "inline-block"}),
    ], style={"textAlign": "center", "margin": "16px 0"}),

    # Description
    html.Details([
        html.Summary(
            "Explanatory text (click to expand)",
            style={"fontWeight": "bold", "cursor": "pointer", "fontSize": 16},
        ),
        dcc.Markdown(
            DESCRIPTION or "*[ Description placeholder — edit DESCRIPTION in config.py ]*",
            dangerously_allow_html=True,
            style={
                "color": "#888" if not DESCRIPTION else "#333",
                "fontSize": 16,
                "textAlign": "justify",
                "margin": "8px 40px 16px",
            },
        ),
    ], style={"margin": "10px 40px 16px"}),

    # Heatmap
    dcc.Loading(
        dcc.Graph(id="heatmap", config={"displayModeBar": True}),
        type="circle",
    ),

    # Link table
    html.Details([
        html.Summary(
            "Links to station landing pages and data objects (click to expand)",
            style={"fontWeight": "bold", "cursor": "pointer", "fontSize": 16},
        ),
        html.Div(id="link-table"),
    ], style={"margin": "10px 40px 40px"}),

], style={"maxWidth": 1400, "margin": "0 auto"})


# ---------------------------------------------------------------------------
# Callbacks
# ---------------------------------------------------------------------------
@callback(
    Output("n-months", "value"),
    Input("url", "search"),
    prevent_initial_call=False,
)
def set_months_from_url(search):
    if search:
        params = parse_qs(search.lstrip("?"))
        if "months" in params:
            try:
                n = int(params["months"][0])
                return max(1, min(n, N_MONTHS_TOTAL or n))
            except ValueError:
                pass
    return DEFAULT_N_MONTHS


@callback(
    Output("heatmap", "figure"),
    Output("link-table", "children"),
    Output("last-refreshed", "children"),
    Input("n-months", "value"),
    Input("cmap", "value"),
    Input("refresh-btn", "n_clicks"),
)
def update_heatmap(n, cmap_name, _refresh_clicks):
    force = ctx.triggered_id == "refresh-btn"
    d = load_data(force=force)
    kpi_pct = d["kpi_pct"]
    kpi_nvalid = d["kpi_nvalid"]
    kpi_nqc2 = d["kpi_nqc2"]
    kpi_ndays = d["kpi_ndays"]
    nrt_latest = d["nrt_latest"]
    nrt_urls = d["nrt_urls"]
    nrt_start = d["nrt_start"]
    station_uri_lookup = d["station_uri_lookup"]
    l2_latest = d["l2_latest"]
    l2_urls = d["l2_urls"]
    operational_period = d["operational_period"]
    station_events = d.get("station_events", {})

    n = max(1, min(n or DEFAULT_N_MONTHS, len(kpi_pct.columns)))

    cols = list(kpi_pct.columns)[-n:]
    pct = kpi_pct[cols]
    nv = kpi_nvalid[cols]
    nq = kpi_nqc2[cols]
    nd = kpi_ndays[cols]


    stations = list(pct.index)
    col_labels = [str(c) for c in cols]
    z = pct.values.tolist()

    cell_text = [
        [f"{v:.0f}%" if pd.notna(v) else "" for v in row]
        for row in z
    ]

    # Per-station last month with Level-2 data, over the FULL history (not just
    # the visible window) — otherwise the hover wrongly reports "no data
    # published" for stations whose data lies entirely before the shown months.
    last_l2_month = {}
    for s in stations:
        row = kpi_pct.loc[s]
        valid = row.index[row.notna()]
        last_l2_month[s] = valid.max() if len(valid) else None

    hover = [
        [
            (
                f"<b>{stations[r]}</b><br>"
                f"Month: {col_labels[c]}<br>"
                + (
                    f"Days with measurements: {int(nd.iloc[r, c])}<br>"
                    f"Total measurements: {int(nv.iloc[r, c])}<br>"
                    f"Good measurements: {int(nq.iloc[r, c])} ({z[r][c]:.1f}%)"
                    if pd.notna(z[r][c])
                    else ("No level 2 data published" if last_l2_month[stations[r]] is None
                          else ("No level 2 since last release" if cols[c] > last_l2_month[stations[r]]
                                else "No level 2 data"))
                )
            )
            for c in range(len(col_labels))
        ]
        for r in range(len(stations))
    ]

    # --- Two rows per station: main (L2 heatmap) + sub-row (NRT & events) ---
    # The heatmap gets explicit y cell *edges* (len = rows + 1) so the main and
    # sub-rows can have different heights; sub-rows are empty (gap) cells.
    main_y = [i * ROW_PITCH + ROW_MAIN_H / 2 for i in range(len(stations))]
    sub_y = [i * ROW_PITCH + ROW_MAIN_H + ROW_SUB_H / 2 for i in range(len(stations))]
    y_edges = [0.0]
    for i in range(len(stations)):
        y_edges += [i * ROW_PITCH + ROW_MAIN_H, (i + 1) * ROW_PITCH]
    y_range = [len(stations) * ROW_PITCH, 0]  # reversed: first station on top

    # Visible date window on xaxis2, derived from the displayed month columns.
    x2_start = pd.Period(col_labels[0], "M").start_time
    x2_end = (pd.Period(col_labels[-1], "M") + 1).start_time
    now = pd.Timestamp.now()

    def event_span(ev):
        """(start, end) timestamps; end date is inclusive, missing = ongoing."""
        start = pd.Timestamp(ev["start"])
        end = pd.Timestamp(ev["end"]) + pd.Timedelta(days=1) if ev["end"] else now
        return start, end

    def event_dates(ev):
        return f"{ev['start']} → {ev['end'] or 'ongoing'}"

    def sub_row_hover(station, month):
        """Hover for an empty sub-row cell: what the lane holds in that month."""
        m_start, m_end = month.start_time, (month + 1).start_time
        lines = []
        s0, s1 = nrt_start.get(station), nrt_latest.get(station)
        if s0 and s1 and pd.Timestamp(s0) < m_end and pd.Timestamp(s1[:10]) >= m_start:
            lines.append(f"NRT L1 coverage: {s0} → {s1[:10]}")
        for ev in station_events.get(station, []):
            e0, e1 = event_span(ev)
            if e0 < m_end and e1 > m_start:
                lines.append(f"Station event: {_wrap(ev['description'])}<br>({event_dates(ev)})")
        body = "<br>".join(lines) if lines else "No NRT data or station events"
        return f"<b>{station}</b><br>Month: {month}<br>{body}"

    blank_row = [None] * len(col_labels)
    z_rows, text_rows, hover_rows = [], [], []
    for r, s in enumerate(stations):
        z_rows += [z[r], blank_row]
        text_rows += [cell_text[r], [""] * len(col_labels)]
        hover_rows += [hover[r], [sub_row_hover(s, c) for c in cols]]

    nrt_labels = [
        (
            f'<a href="{nrt_urls.get(s, "")}" target="_blank">'
            f"{nrt_start.get(s, '?')} → {nrt_latest.get(s, '?')[:10]}"
            f"</a>"
        )
        if nrt_latest.get(s) and nrt_urls.get(s)
        else (
            f"{nrt_start.get(s, '?')} → {nrt_latest.get(s, '?')[:10]}"
            if nrt_latest.get(s) else "—"
        )
        for s in stations
    ]

    show_numbers = n <= 24

    fig = go.Figure(go.Heatmap(
        z=z_rows,
        x=col_labels,
        y=y_edges,
        colorscale=cmap_name,
        zmin=0, zmax=100,
        text=text_rows,
        texttemplate="%{text}" if show_numbers else "",
        textfont=dict(size=12, family="Arial, sans-serif"),
        hovertext=hover_rows,
        hoverinfo="text",
        showscale=not show_numbers,
        colorbar=dict(
            orientation="h",
            x=0.5, xanchor="center",
            y=-0.18, yanchor="top",
            thickness=15,
            len=0.5,
            title=dict(text="%", side="bottom"),
            tickfont=dict(size=12, family="Arial, sans-serif"),
        ),
        xgap=1, ygap=1,
    ))

    fig.update_layout(
        font=dict(family="Arial, sans-serif", size=13),
        title=dict(
            text=(
                f"<b>Percentage of good quality fCO\u2082 measurements in Level 2 data</b>"
                f"  |  Last {n} month{'s' if n != 1 else ''}"
                f"  ({col_labels[0]} → {col_labels[-1]})"
            ),
            font=dict(size=18, family="Arial, sans-serif"),
        ),
        xaxis=dict(
            tickangle=0, side="bottom", title="<b>Month</b>",
            tickfont=dict(size=13, family="Arial, sans-serif"),
            title_font=dict(size=15, family="Arial, sans-serif"),
            showgrid=False,
        ),
        xaxis2=dict(
            overlaying="x",
            side="bottom",
            type="date",
            range=[x2_start.strftime("%Y-%m-%d"), x2_end.strftime("%Y-%m-%d")],
            showticklabels=False,
            showgrid=False,
            zeroline=False,
        ),
        yaxis=dict(
            type="linear",
            range=y_range,
            tickmode="array",
            tickvals=main_y,
            ticktext=[
                f'<a href="{station_uri_lookup.get(s, "")}" target="_blank">{s}</a>'
                if station_uri_lookup.get(s) else s
                for s in stations
            ],
            title="<b>Station</b>",
            ticklabelstandoff=26,
            tickfont=dict(size=13, family="Arial, sans-serif"),
            title_font=dict(size=15, family="Arial, sans-serif"),
            showgrid=False,
            zeroline=False,
        ),
        yaxis2=dict(
            overlaying="y",
            side="right",
            type="linear",
            range=y_range,
            tickmode="array",
            tickvals=sub_y,
            ticktext=nrt_labels,
            title="",
            ticklabelstandoff=15,
            showgrid=False,
            zeroline=False,
            tickfont=dict(size=12, color="#555", family="Arial, sans-serif"),
        ),
        barmode="overlay",
        height=max(400, int(PX_PER_ROW_UNIT * ROW_PITCH * len(stations)) + 140),
        margin=dict(l=280, r=200, t=70, b=90),
        paper_bgcolor="#fafafa",
        plot_bgcolor="#fafafa",
    )

    fig.add_annotation(
        text="<b>Latest NRT Data</b>",
        xref="paper", yref="paper",
        x=1.02, y=1.01,
        xanchor="left", yanchor="bottom",
        showarrow=False,
        font=dict(size=15, family="Arial, sans-serif"),
    )

    # Info icon next to the station name (left y-axis) for stations that declare
    # an operational period. Hovering the icon reveals the period text.
    # Annotations are the only margin-capable element that supports hover, so the
    # icon both marks and triggers the tooltip.
    for i, station in enumerate(stations):
        period = operational_period.get(station)
        if not period:
            continue
        fig.add_annotation(
            text="ⓘ",  # U+24D8 circled "i" info glyph
            x=0, xref="paper", xanchor="right", xshift=-4,
            y=main_y[i], yref="y",
            showarrow=False,
            font=dict(size=14, color="#1a73e8", family="Arial, sans-serif"),
            hovertext=period,
            hoverlabel=dict(
                bgcolor="#ffffff",
                bordercolor="#1a73e8",
                font=dict(size=12, color="#222", family="Arial, sans-serif"),
            ),
            captureevents=True,
        )

    # Invisible trace to activate yaxis2
    fig.add_trace(go.Scatter(
        x=[None] * len(stations),
        y=sub_y,
        yaxis="y2",
        mode="markers",
        marker=dict(opacity=0),
        showlegend=False,
        hoverinfo="skip",
    ))

    # Thin separator line under each station's sub-row, grouping the two rows.
    for i in range(len(stations) - 1):
        fig.add_shape(
            type="line", layer="below",
            xref="paper", x0=0, x1=1,
            yref="y", y0=(i + 1) * ROW_PITCH, y1=(i + 1) * ROW_PITCH,
            line=dict(color="#dddddd", width=1),
        )

    event_hoverlabel = dict(
        bgcolor="#fff8e6",
        bordercolor=EVENT_COLOR,
        font=dict(size=12, color="#222", family="Arial, sans-serif"),
    )

    def add_timeline_bar(y, start, end, width, hover, hoverlabel=None, **marker):
        """Horizontal bar on the date axis (xaxis2) from start to end.

        Bars (unlike line traces) show their hover anywhere along their length.
        Returns the clipped (start, end), or None if outside the visible window.
        """
        b0, b1 = max(start, x2_start), min(end, x2_end)
        if b0 >= b1:
            return None
        fig.add_trace(go.Bar(
            orientation="h",
            base=[b0.strftime("%Y-%m-%d %H:%M:%S")],
            x=[(b1 - b0).total_seconds() * 1000],  # duration in ms on a date axis
            y=[y],
            width=width,
            xaxis="x2", yaxis="y",
            marker=marker,
            showlegend=False,
            hovertemplate=hover + "<extra></extra>",
            hoverlabel=hoverlabel,
        ))
        return b0, b1

    for i, station in enumerate(stations):
        # NRT (Level 1) coverage — grey bar at day resolution.
        start_str = nrt_start.get(station)
        end_str = nrt_latest.get(station)
        if start_str and end_str:
            clipped = add_timeline_bar(
                sub_y[i], pd.Timestamp(start_str[:10]), pd.Timestamp(end_str[:10]),
                NRT_BAR_WIDTH,
                f"<b>{station}</b><br>NRT L1 coverage<br>{start_str[:10]} → {end_str[:10]}",
                color="rgba(105,105,105,0.4)",
            )
            if clipped:
                fig.add_annotation(
                    text="<b>NRT</b>",
                    x=clipped[1].strftime("%Y-%m-%d %H:%M:%S"), y=sub_y[i],
                    xref="x2", yref="y",
                    showarrow=False,
                    xanchor="right",
                    xshift=3,
                    font=dict(size=11, color="rgba(80,80,80,0.8)", family="Arial, sans-serif"),
                )

        # Station events — hatched amber bars drawn over the NRT bar. Ongoing
        # events (no end date) run up to now.
        for ev in station_events.get(station, []):
            hover_text = (
                f"<b>{station}</b><br>"
                f"Station event<br>"
                f"{_wrap(ev['description'])}<br>"
                f"{event_dates(ev)}"
            )
            add_timeline_bar(
                sub_y[i], *event_span(ev), EVENT_BAR_WIDTH, hover_text,
                hoverlabel=event_hoverlabel,
                color=EVENT_FILL,
                line=dict(color=EVENT_COLOR, width=1),
                pattern=dict(shape="/", fgcolor=EVENT_COLOR, size=6, solidity=0.3),
            )

    # Build link table
    table_rows = []
    th_style = {"textAlign": "left", "borderBottom": "1px solid #ccc", "paddingRight": "24px"}
    td_style = {"paddingRight": "24px"}
    for s in stations:
        s_uri = station_uri_lookup.get(s, "")
        l2_date = l2_latest.get(s)
        l2_url = l2_urls.get(s)
        nrt_date = nrt_latest.get(s)
        nrt_url = nrt_urls.get(s)

        station_cell = (
            html.A(s, href=s_uri, target="_blank") if s_uri
            else html.Span(s)
        )
        l2_cell = (
            html.A(l2_date, href=l2_url, target="_blank") if l2_date and l2_url
            else html.Span(l2_date if l2_date else "—")
        )
        nrt_cell = (
            html.A(nrt_date, href=nrt_url, target="_blank") if nrt_date and nrt_url
            else html.Span("—")
        )
        table_rows.append(html.Tr([
            html.Td(station_cell, style=td_style),
            html.Td(l2_cell, style=td_style),
            html.Td(nrt_cell, style=td_style),
        ]))

    link_table = html.Table(
        [
            html.Thead(html.Tr([
                html.Th("Station", style=th_style),
                html.Th("Latest L2 Release", style=th_style),
                html.Th("Latest NRT Data", style=th_style),
            ])),
            html.Tbody(table_rows),
        ],
        style={"borderCollapse": "collapse", "fontSize": 13, "marginTop": 6},
    )

    return fig, link_table, f"Data last refreshed: {d['last_refreshed']}"


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    debug = os.environ.get("DASH_DEBUG", "false").lower() == "true"
    logger.info("Dashboard available at http://127.0.0.1:8050")
    app.run(debug=debug, dev_tools_ui=False, dev_tools_props_check=False, host="0.0.0.0", port=8050)
