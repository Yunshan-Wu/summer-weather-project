"""Download, check and store local summer weather from Open-Meteo."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
import json
import sqlite3

import numpy as np
import pandas as pd
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

API = "https://archive-api.open-meteo.com/v1/archive"
DOCS = "https://open-meteo.com/en/docs/historical-weather-api"
MODEL = "era5"
VARIABLES = {"temperature_2m_max": "°C", "rain_sum": "mm"}
YEARS = range(2015, 2025)
EXPECTED_DAYS = 92
HOT_THRESHOLD = 32
CITIES = [
    ("nyc", "New York City", 40.7128, -74.0060, "America/New_York", "#245AB4"),
    ("chi", "Chicago", 41.8781, -87.6298, "America/Chicago", "#7050A0"),
    ("la", "Los Angeles", 34.0522, -118.2437, "America/Los_Angeles", "#008272"),
    ("hou", "Houston", 29.7604, -95.3698, "America/Chicago", "#C34C25"),
]
DATA_DIR = (Path(__file__).resolve().parent if "__file__" in globals() else Path.cwd()) / "data"
DB_PATH = DATA_DIR / "weather.db"
AUDIT_PATH = DATA_DIR / "ingestion_audit.json"


def api_session():
    """Retry brief network failures and transient HTTP errors."""
    session = requests.Session()
    retry = Retry(total=3, backoff_factor=1, status_forcelist=[429, 500, 502, 503, 504])
    session.mount("https://", HTTPAdapter(max_retries=retry))
    return session


def fetch_daily(session, city, start, end, named_timezone_probe=False):
    city_id, _, latitude, longitude, tz, _ = city
    offsets = {
        int(day.utcoffset().total_seconds())
        for day in pd.date_range(start, end, tz=ZoneInfo(tz))
    }
    if len(offsets) != 1:
        raise ValueError(f"{city_id}: the request must stay within one local UTC offset")
    offset = offsets.pop()
    if offset % 3600:
        raise ValueError(f"{city_id}: the UTC offset must be a whole hour")
    # The archive API resolves named zones at request time. Use the offset
    # that applied during the sample dates; Etc/GMT names use reversed signs.
    api_timezone = tz if named_timezone_probe else f"Etc/GMT{-(offset // 3600):+d}"
    params = {
        "latitude": latitude, "longitude": longitude,
        "start_date": start, "end_date": end, "timezone": api_timezone,
        "models": MODEL, "daily": ",".join(VARIABLES),
        "temperature_unit": "celsius", "precipitation_unit": "mm",
    }
    try:
        response = session.get(API, params=params, timeout=(10, 40))
        response.raise_for_status()
        payload = response.json()
        if payload.get("error"):
            raise ValueError(payload.get("reason", "API reported an error"))
        daily = payload["daily"]
        units = payload["daily_units"]
        if payload["timezone"] != api_timezone or units.get("time") != "iso8601":
            raise ValueError("Unexpected timezone or date format")
        if not named_timezone_probe and payload["utc_offset_seconds"] != offset:
            raise ValueError("API offset differs from the historical local offset")
        for variable, unit in VARIABLES.items():
            if units[variable] != unit or len(daily[variable]) != len(daily["time"]):
                raise ValueError(f"Unexpected unit or array length for {variable}")
    except (requests.RequestException, ValueError, KeyError, TypeError, AttributeError) as error:
        raise RuntimeError(f"{city_id} {start} through {end}: {error}") from error

    metadata = {
        "city_id": city_id, "requested_model": MODEL, "request_url": response.url,
        "http_status": response.status_code, "local_timezone": tz, "timezone": api_timezone,
        "utc_offset_seconds": payload["utc_offset_seconds"], "units": units,
        "returned_latitude": payload["latitude"], "returned_longitude": payload["longitude"],
        "retrieved_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    frame = pd.DataFrame({key: daily[key] for key in ("time", *VARIABLES)})
    return frame, metadata


def smoke_test(session):
    start, end = "2024-06-01", "2024-06-03"
    frame, metadata = fetch_daily(session, CITIES[0], start, end)
    _, probe = fetch_daily(session, CITIES[0], start, end, named_timezone_probe=True)
    expected = pd.date_range(start, end).strftime("%Y-%m-%d").tolist()
    if frame["time"].tolist() != expected or frame.isna().any().any():
        raise ValueError("New York City smoke test returned unexpected dates or missing values")
    return {**metadata, "daily": frame.to_dict(orient="list"), "named_timezone_probe": probe}


def clean_daily(frame, city_id, start, end):
    fields = list(VARIABLES)
    frame = frame.copy()
    raw_rows = len(frame)
    dates = pd.to_datetime(frame.pop("time"), format="%Y-%m-%d", errors="coerce")
    in_window = dates.between(start, end)
    frame = frame.loc[in_window].copy()
    frame["local_date"] = dates.loc[in_window].dt.strftime("%Y-%m-%d")

    for field in fields:
        frame[field] = pd.to_numeric(frame[field], errors="coerce").astype(float)
        frame.loc[~np.isfinite(frame[field]), field] = np.nan
    frame.loc[frame["rain_sum"].lt(0), "rain_sum"] = np.nan

    # Prefer the row with the most valid measurements for a repeated date.
    frame["valid_fields"] = frame[fields].notna().sum(axis=1)
    frame = frame.sort_values("valid_fields", ascending=False, kind="stable")
    duplicates = int(frame.duplicated("local_date").sum())
    frame = frame.drop_duplicates("local_date").sort_values("local_date")
    frame["city_id"] = city_id
    audit = {
        "raw_rows": raw_rows,
        "invalid_or_outside_dates": int((~in_window).sum()),
        "duplicate_rows_removed": duplicates,
        "stored_city_days": len(frame),
        "missing_dates": EXPECTED_DAYS - len(frame),
        "valid_temperature_days": int(frame["temperature_2m_max"].count()),
        "valid_rain_days": int(frame["rain_sum"].count()),
        "valid_both_days": int(frame[fields].notna().all(axis=1).sum()),
        "null_temperature_on_returned_dates": int(frame["temperature_2m_max"].isna().sum()),
        "null_rain_on_returned_dates": int(frame["rain_sum"].isna().sum()),
        "zero_rain_days": int(frame["rain_sum"].eq(0).sum()),
    }
    return frame[["city_id", "local_date", *fields]], audit


def write_database(daily, db_path):
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(db_path)) as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        with conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS cities (
                    city_id TEXT PRIMARY KEY, name TEXT NOT NULL,
                    latitude REAL NOT NULL, longitude REAL NOT NULL,
                    timezone TEXT NOT NULL, color TEXT NOT NULL
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS daily_weather (
                    city_id TEXT NOT NULL REFERENCES cities(city_id),
                    local_date TEXT NOT NULL,
                    temperature_2m_max REAL,
                    rain_sum REAL CHECK (rain_sum >= 0),
                    PRIMARY KEY (city_id, local_date)
                )
            """)
            # Replace the snapshot in one transaction after all downloads succeed.
            conn.execute("DELETE FROM daily_weather")
            conn.execute("DELETE FROM cities")
            conn.executemany("INSERT INTO cities VALUES (?, ?, ?, ?, ?, ?)", CITIES)
            rows = daily.astype(object).where(daily.notna(), None)
            conn.executemany("INSERT INTO daily_weather VALUES (?, ?, ?, ?)",
                             rows.itertuples(index=False, name=None))


def run_pipeline(db_path=DB_PATH, audit_path=AUDIT_PATH):
    frames, records = [], []
    with api_session() as session:
        smoke = smoke_test(session)
        print(f"Smoke test HTTP {smoke['http_status']} | request model {MODEL} | {smoke['daily']}", flush=True)
        for city in CITIES:
            for year in YEARS:
                start, end = f"{year}-06-01", f"{year}-08-31"
                raw, metadata = fetch_daily(session, city, start, end)
                clean, audit = clean_daily(raw, city[0], start, end)
                frames.append(clean)
                records.append({**metadata, "year": year, **audit})
                print(f"{city[0]} {year}: {len(clean)} days", flush=True)

    write_database(pd.concat(frames, ignore_index=True), db_path)
    audit_path.parent.mkdir(parents=True, exist_ok=True)
    audit_path.write_text(json.dumps({
        "source": API, "documentation": DOCS,
        "expected_days_per_summer": EXPECTED_DAYS,
        "smoke_test": smoke, "seasons": records,
    }, indent=2) + "\n", encoding="utf-8")
    return pd.DataFrame(records)


def read_daily(city_ids, start_year, end_year, db_path=DB_PATH):
    """Read the requested cities and date window with bound SQL values."""
    placeholders = ", ".join("?" for _ in city_ids)
    query = f"""
        SELECT d.city_id, c.name, d.local_date, d.temperature_2m_max, d.rain_sum
        FROM daily_weather AS d JOIN cities AS c USING (city_id)
        WHERE d.city_id IN ({placeholders})
          AND d.local_date BETWEEN ? AND ?
          AND substr(d.local_date, 6) BETWEEN '06-01' AND '08-31'
        ORDER BY d.city_id, d.local_date
    """
    params = [*city_ids, f"{start_year}-06-01", f"{end_year}-08-31"]
    with closing(sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        return pd.read_sql_query(query, conn, params=params)


def summarize_summers(daily, city_ids, years):
    """Return one row per requested city-summer, even if all dates are absent."""
    days = daily.assign(
        year=pd.to_datetime(daily["local_date"]).dt.year,
        hot=daily["temperature_2m_max"].ge(HOT_THRESHOLD),
    )
    groups = days.groupby(["city_id", "year"])
    coverage = groups.agg(
        stored_days=("local_date", "size"),
        temperature_days=("temperature_2m_max", "count"),
        rain_days=("rain_sum", "count"),
        hot_days=("hot", "sum"),
    )
    coverage["rain_mm"] = groups["rain_sum"].sum(min_count=EXPECTED_DAYS).round(2)
    requested = pd.MultiIndex.from_product([city_ids, years], names=["city_id", "year"])
    coverage = coverage.reindex(requested)
    counts = ["stored_days", "temperature_days", "rain_days"]
    coverage[counts] = coverage[counts].fillna(0).astype(int)
    coverage["heat_complete"] = coverage["temperature_days"].eq(EXPECTED_DAYS)
    coverage["rain_complete"] = coverage["rain_days"].eq(EXPECTED_DAYS)
    coverage["hot_days"] = coverage["hot_days"].where(coverage["heat_complete"]).astype("Int64")
    coverage["rain_mm"] = coverage["rain_mm"].where(coverage["rain_complete"])
    return coverage.reset_index()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--smoke", action="store_true", help="Run only the three-day API check")
    args = parser.parse_args()
    if args.smoke:
        with api_session() as session:
            print(json.dumps(smoke_test(session), indent=2))
    else:
        report = run_pipeline()
        fields = ["raw_rows", "stored_city_days", "valid_both_days", "missing_dates",
                  "duplicate_rows_removed", "null_temperature_on_returned_dates",
                  "null_rain_on_returned_dates", "zero_rain_days"]
        print(report[fields].sum().to_string())

