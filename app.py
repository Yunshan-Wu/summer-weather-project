"""Interactive views of the validated SQLite weather snapshot."""
from dash import Dash, Input, Output, dcc, html
import plotly.graph_objects as go

from data_pipeline import CITIES, DB_PATH, DOCS, YEARS, EXPECTED_DAYS, read_daily, summarize_summers

CITY_IDS = [city[0] for city in CITIES]
CITY_NAMES = {city[0]: city[1] for city in CITIES}
CITY_COLORS = {city[0]: city[5] for city in CITIES}
YEAR_MIN, YEAR_MAX = min(YEARS), max(YEARS)


def build_figures(summary, city_ids, years, message=None):
    heat, rain, paired = [go.Figure() for _ in range(3)]
    for city_id in city_ids:
        season = summary.loc[summary["city_id"].eq(city_id)]
        if season.empty:
            continue
        common = {"name": CITY_NAMES[city_id], "marker_color": CITY_COLORS[city_id]}
        both = season.loc[season["heat_complete"] & season["rain_complete"]]
        if season["heat_complete"].any():
            heat.add_trace(go.Scatter(
                **common, x=season["year"].tolist(), y=season["hot_days"].tolist(),
                mode="lines+markers", line_width=2.5, marker_size=7,
                connectgaps=False,
                hovertemplate="%{x}<br>%{y} hot days<extra>%{fullData.name}</extra>",
            ))
        if season["rain_complete"].any():
            rain.add_trace(go.Bar(
                **common, x=season["year"].tolist(), y=season["rain_mm"].tolist(),
                hovertemplate="%{x}<br>%{y:.1f} mm rain<extra>%{fullData.name}</extra>",
            ))
        if not both.empty:
            paired.add_trace(go.Scatter(
                **common, x=both["hot_days"].tolist(), y=both["rain_mm"].tolist(),
                customdata=both["year"].tolist(), mode="markers",
                marker={"size": 10, "opacity": 0.86, "line": {"width": 1, "color": "white"}},
                hovertemplate="%{customdata}<br>%{x} hot days<br>%{y:.1f} mm rain<extra>%{fullData.name}</extra>",
            ))

    chart_specs = [
        (heat, "Hot days by summer", "Year", "Days ≥ 32 °C", "No complete temperature seasons"),
        (rain, "Total rainfall by summer", "Year", "Rainfall (mm)", "No complete rainfall seasons"),
        (paired, "Heat and rainfall together", "Hot days ≥ 32 °C", "Rainfall (mm)", "No seasons complete for both metrics"),
    ]
    for fig, title, x_label, y_label, empty in chart_specs:
        fig.update_layout(
            template="plotly_white", title={"text": title, "x": 0.04, "font": {"size": 19}},
            font={"family": "Segoe UI, Arial, sans-serif", "size": 12, "color": "#17283A"},
            margin={"l": 64, "r": 18, "t": 53, "b": 96}, height=380,
            xaxis_title=x_label, yaxis_title=y_label, barmode="group",
            legend={"orientation": "h", "x": 0, "y": -0.33, "font": {"size": 10}},
            hoverlabel={"bgcolor": "#17283A", "font_color": "white"},
        )
        if fig is heat or fig is rain:
            lo, hi = years[0], years[-1]
            fig.update_xaxes(tickmode="array", tickvals=list(years), tickangle=0,
                            range=[lo - 0.55, hi + 0.55], showgrid=False)
        else:
            fig.update_xaxes(rangemode="tozero")
        fig.update_yaxes(rangemode="tozero", gridcolor="#E6EDF3")
        if fig is heat:
            fig.update_yaxes(dtick=10 if len(city_ids) > 1 else None, tickformat="d")
        if not fig.data:
            fig.update_xaxes(visible=False)
            fig.update_yaxes(visible=False)
            fig.add_annotation(text=message or empty, x=0.5, y=0.55, xref="paper",
                               yref="paper", showarrow=False, font={"size": 13})
    return heat, rain, paired


app = Dash(__name__, title="Summer Heat and Rainfall", update_title=None)
app.layout = html.Main([
    html.Header([
        html.P("U.S. SUMMER WEATHER  /  2015–2024", className="eyebrow"),
        html.H1("Summer Heat and Rainfall Across Four U.S. Cities"),
        html.P("Compare hot days and rainfall from June through August at four fixed sample locations."),
    ], className="intro"),
    html.Section([
        html.Div([
            html.Label("Cities", htmlFor="cities"),
            dcc.Dropdown(id="cities", options=[{"label": CITY_NAMES[c], "value": c}
                                              for c in CITY_IDS],
                         value=CITY_IDS, multi=True, placeholder="Select cities"),
        ]),
        html.Div([
            html.Label("Summer years", id="years-label"),
            dcc.RangeSlider(id="years", min=YEAR_MIN, max=YEAR_MAX, step=1,
                            marks={year: str(year) for year in YEARS},
                            value=[YEAR_MIN, YEAR_MAX], allowCross=False),
        ]),
    ], className="controls", **{"aria-label": "Dashboard filters"}),
    html.Div(id="coverage", role="status", className="coverage"),
    html.Section([
        dcc.Graph(id="heat", config={"displaylogo": False}, className="chart"),
        dcc.Graph(id="rain", config={"displaylogo": False}, className="chart"),
        dcc.Graph(id="paired", config={"displaylogo": False}, className="chart"),
    ], className="charts", **{"aria-label": "Seasonal weather charts"}),
    html.Footer([
        html.Span("A hot day has a daily maximum of at least 32 °C. Each complete metric uses 92 local days."),
        html.Span([" ERA5 reanalysis via ", html.A("Open-Meteo", href=DOCS), " (",
                   html.A("CC BY 4.0", href="https://creativecommons.org/licenses/by/4.0/"), ")."]),
    ]),
])


@app.callback(
    Output("heat", "figure"), Output("rain", "figure"), Output("paired", "figure"),
    Output("coverage", "children"), Input("cities", "value"), Input("years", "value"),
)
def update_dashboard(selected, bounds):
    lo, hi = bounds or [YEAR_MIN, YEAR_MAX]
    years = range(lo, hi + 1)
    city_ids = [city_id for city_id in CITY_IDS if city_id in (selected or [])]
    span = str(lo) if lo == hi else f"{lo}–{hi}"
    if not city_ids:
        message = "Select at least one city."
        return (*build_figures(None, [], years, message), message)

    daily = read_daily(city_ids, lo, hi, DB_PATH)
    if daily.empty:
        message = "No records for this selection."
        return (*build_figures(None, [], years, message), message)

    summary = summarize_summers(daily, city_ids, years)
    heat_count = summary["heat_complete"].sum()
    rain_count = summary["rain_complete"].sum()
    paired_count = (summary["heat_complete"] & summary["rain_complete"]).sum()
    names = ", ".join(CITY_NAMES[city] for city in city_ids)
    status = [
        html.Strong(f"{names} ({span})"),
        html.Span(f"{paired_count}/{len(summary)} city-summers complete for both metrics"),
    ]
    if paired_count != len(summary):
        status.append(html.Span(
            f"Heat complete {heat_count}/{len(summary)}. Rain complete {rain_count}/{len(summary)}. "
            f"Each metric needs {EXPECTED_DAYS} valid days. Incomplete values are omitted."
        ))
        incomplete = summary.loc[~(summary["heat_complete"] & summary["rain_complete"])]
        status.append(html.Ul([
            html.Li(f"{CITY_NAMES[row.city_id]}, {row.year}: "
                    f"temperature {row.temperature_days}/92, rain {row.rain_days}/92")
            for row in incomplete.itertuples()
        ]))
    return (*build_figures(summary, city_ids, years), status)


if __name__ == "__main__":
    if not DB_PATH.is_file():
        raise SystemExit("Run python data_pipeline.py first to build the SQLite database.")
    app.run(host="127.0.0.1", port=8050, debug=False)

