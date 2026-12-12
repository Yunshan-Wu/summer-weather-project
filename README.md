# Summer Heat and Rainfall Across Four U.S. Cities

HUDM5001002 Programming for Data Science

Compare summer weather at four representative U.S. locations. The dashboard is designed for classmates and readers who want to explore three questions.

1. How many hot days did each location have each summer?
2. How did each location's total summer rainfall change from year to year?
3. How did hot-day counts and rain totals pair within the same city and summer?

![Live Dash dashboard showing four cities and all ten summers](media/dashboard.png)

## Run locally

Use Python 3.10 or later. The project was run with Python 3.12. From the extracted project folder, create an environment and install the requirements.

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python app.py
```

On macOS or Linux use `.venv/bin/python` in the last two commands. Open [the local dashboard](http://127.0.0.1:8050/). The app uses the included `data/weather.db`, so starting the dashboard needs no API requests. Stop the server with Ctrl+C.

Use the city selector to clear or select any combination of cities. Drag the two year handles to set an inclusive range. For a single summer, move both handles to the same year. Hover over a dot in the scatterplot to see its city, year, hot days and rainfall. An empty city selection clears all charts.

To check the API or refresh the snapshot, use the same environment's Python.

```powershell
.\.venv\Scripts\python data_pipeline.py --smoke
.\.venv\Scripts\python data_pipeline.py
```

The refresh makes a three-day check followed by 40 city-season requests. It writes the snapshot after those requests complete. `data/ingestion_audit.json` records the request URLs, response units, returned grid coordinates, timestamps and row counts. Internet access is required for the refresh.

Open `final_project.ipynb` in Jupyter to view the saved analysis and charts. Running all cells fetches the source data and creates a separate `notebook_data/` directory.

```powershell
.\.venv\Scripts\python -m jupyter notebook final_project.ipynb
```

## Source and scope

| Sample location | Latitude | Longitude | Local time zone | June–August UTC offset |
|---|---:|---:|---|---:|
| New York City | 40.7128 | −74.0060 | America/New_York | −04:00 |
| Chicago | 41.8781 | −87.6298 | America/Chicago | −05:00 |
| Los Angeles | 34.0522 | −118.2437 | America/Los_Angeles | −07:00 |
| Houston | 29.7604 | −95.3698 | America/Chicago | −05:00 |

The included snapshot was retrieved on December 11, 2026 from the [Open-Meteo Historical Weather API](https://open-meteo.com/en/docs/historical-weather-api) at `https://archive-api.open-meteo.com/v1/archive`. All 40 queries use `models=era5`, `temperature_2m_max` in °C, and `rain_sum` in mm. The request URL records the model. The response records the dates, units and offset.

The API resolves a named time zone using the request date. Each June–August window here has one constant local offset. The pipeline looks it up from the city's named zone and requests the equivalent fixed-offset `Etc/GMT` zone. The sign in an `Etc/GMT` name is reversed, so `Etc/GMT+4` means UTC−04:00. A separate named-zone test documents the difference in the audit.

The results describe ERA5 reanalysis estimates at four sampled locations for June 1 through August 31 in 2015–2024. They support comparisons within the sample period. Causes, citywide station measurements and long-term trends are outside the study scope.

Weather data by Open-Meteo under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The project selects, cleans, stores and aggregates source values. [Open-Meteo API citation](https://doi.org/10.5281/zenodo.7970649), [ECMWF ERA5 data citation](https://doi.org/10.24381/cds.adbb2d47), [Source attribution terms](https://open-meteo.com/en/licence).

## Data flow

**Open-Meteo → Pandas → SQLite → Dash and Plotly**

- `data_pipeline.py` verifies HTTP status, JSON arrays, dates, units and local UTC offset. Pandas filters to each requested summer, converts numeric values and keeps one row per city and local date. Missing or invalid measurements remain null. A valid zero remains zero.
- SQLite keeps city metadata in `cities` and daily values in `daily_weather`. A composite primary key on `(city_id, local_date)` keeps each date unique. A refresh replaces rows in one transaction.
- `app.py` binds city IDs and date bounds as SQL parameters. Pandas groups selected rows by city and year. A hot day has a daily maximum of at least 32 °C. Each metric needs 92 valid days to appear. The scatterplot requires both metrics to be complete.
- One Dash callback accepts the city list and year range and returns all three Plotly figures and the coverage message.

## Findings from the included snapshot

All 3,680 expected city-days are present, with no null measurements or duplicate input dates. There are 2,009 valid zero-rain days and all 40 city-summers are complete for both metrics.

- Houston led in hot-day counts in each sampled year, with 44–84 days per summer.
- Los Angeles received the least summer rain in all ten years, including 0.0 mm in 2016.
- Houston had 44 hot days and 932.4 mm of rain in 2017. In 2023 it had 84 hot days and 67.7 mm of rain.

![Live dashboard filtered to Houston in 2024](media/dashboard_filtered.png)

## Included files

| File | Contents |
|---|---|
| `final_project.ipynb` | Standalone analysis notebook with saved results and charts |
| `data_pipeline.py` | API requests, cleaning, SQLite refresh and shared aggregation |
| `app.py` and `assets/dashboard.css` | Dash layout, filters, and three Plotly charts |
| `data/weather.db` and `data/ingestion_audit.json` | Local weather snapshot and source audit |
| `requirements.txt` | Python dependencies |
| `final_presentation.pptx` | Eight editable presentation slides |
| `presentation_script.docx` | Ten-minute English script for three speakers |
| `final_presentation_review.pdf` | Eight-page watermarked review copy |
