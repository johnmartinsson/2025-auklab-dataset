# ============================================================================
# WEATHER DATA LOADERS
# ============================================================================

from __future__ import annotations

import datetime
import glob
import os
import sqlite3

import numpy as np
import pandas as pd

WEATHER_COLS = "tspc, temp, hum, wind_speed_last, wind_dir_last, rain_rate_last, solar_rad"
WEATHER_MEASUREMENT_COLUMNS = [
    "temp",
    "hum",
    "wind_speed_last",
    "wind_dir_last",
    "rain_rate_last",
    "solar_rad",
]
DEFAULT_WIND_DIRECTION_OFFSET_DEGREES = 15.0


def calibrate_wind_direction(
    wind_direction: pd.Series,
    offset_degrees: float = DEFAULT_WIND_DIRECTION_OFFSET_DEGREES,
) -> pd.Series:
    """Apply the weather-station wind-direction calibration offset.

    The station reference appears rotated such that a raw 0 degree reading points
    about 15 degrees clockwise from true north, so we rotate all directions by
    that amount into the geographic frame.
    """
    direction = pd.to_numeric(wind_direction, errors="coerce")
    return (direction + float(offset_degrees)) % 360.0


def circular_mean_degrees(values: pd.Series) -> float:
    values = pd.to_numeric(values, errors="coerce").dropna()
    if values.empty:
        return np.nan

    radians = np.deg2rad(values)
    return float(np.rad2deg(np.arctan2(np.sin(radians).mean(), np.cos(radians).mean())) % 360.0)


def load_all_weather(
    weather_dir: str,
    wind_direction_offset_degrees: float = DEFAULT_WIND_DIRECTION_OFFSET_DEGREES,
) -> pd.DataFrame:
    """Load all per-second WeatherLink SQLite databases under weather_dir.

    Applies unit conversion from US customary to SI (°F→°C, mph→m/s, in/h→mm/h)
    automatically when the maximum temperature exceeds 45 (implying °F input).

    Returns:
        DataFrame with columns: timestamp, temp, hum, wind_speed_last, wind_dir_last,
        rain_rate_last, solar_rad (resampled to 1 Hz), plus hour, date.
    """
    db_files = glob.glob(
        os.path.join(weather_dir, "**", "*_weatherlink.db"), recursive=True
    )
    if not db_files:
        raise FileNotFoundError(f"No *_weatherlink.db files found under {weather_dir}")

    print(f"Found {len(db_files)} weather databases. Loading...")

    chunks: list[pd.DataFrame] = []
    for db in sorted(db_files):
        conn = sqlite3.connect(db)
        try:
            df = pd.read_sql_query(f"SELECT {WEATHER_COLS} FROM conditions", conn)
            if len(df) > 0:
                chunks.append(df)
        except Exception as e:
            print(f"  Warning: Could not load {db}: {e}")
        finally:
            conn.close()

    if not chunks:
        raise ValueError("No weather data loaded from any database")

    weather = pd.concat(chunks, ignore_index=True)
    weather["timestamp"] = pd.to_datetime(weather["tspc"], unit="s")

    # Unit conversion: US customary → SI
    if weather["temp"].max() > 45:
        print("  Converting units: °F→°C, mph→m/s, in/h→mm/h")
        weather["temp"] = (weather["temp"] - 32) * 5 / 9  # °F → °C
        weather["wind_speed_last"] = weather["wind_speed_last"] * 0.44704  # mph → m/s
        weather["rain_rate_last"] = weather["rain_rate_last"] * 25.4  # in/h → mm/h

    print(f"  Calibrating wind direction: +{wind_direction_offset_degrees:g} degrees")
    weather["wind_dir_last"] = calibrate_wind_direction(
        weather["wind_dir_last"],
        offset_degrees=wind_direction_offset_degrees,
    )

    weather = weather.sort_values("timestamp").reset_index(drop=True)
    weather["timestamp"] = weather["timestamp"].dt.round("1s")  # Round to nearest second

    # Add derived columns
    weather["hour"] = weather["timestamp"].dt.hour
    weather["date"] = weather["timestamp"].dt.date

    print(f"Loaded {len(weather):,} seconds of weather data.")
    print(f"  Date range: {weather['timestamp'].min()} → {weather['timestamp'].max()}")
    return weather


def load_weather_hourly_averages(
    weather_dir: str,
    start_time=None,
    end_time=None,
    measurement_columns=None,
    wind_direction_offset_degrees: float = DEFAULT_WIND_DIRECTION_OFFSET_DEGREES,
) -> tuple[pd.DataFrame, pd.Timestamp, pd.Timestamp]:
    """Load WeatherLink data and average each measurement by date and hour."""
    weather = load_all_weather(
        weather_dir,
        wind_direction_offset_degrees=wind_direction_offset_degrees,
    )

    if start_time is not None:
        weather = weather[weather["timestamp"] >= pd.Timestamp(start_time)]
    if end_time is not None:
        weather = weather[weather["timestamp"] <= pd.Timestamp(end_time)]
    if weather.empty:
        raise ValueError("No weather data found in the requested date range")

    measurement_columns = list(measurement_columns or WEATHER_MEASUREMENT_COLUMNS)
    missing_columns = sorted(set(measurement_columns) - set(weather.columns))
    if missing_columns:
        raise ValueError(f"Weather data is missing columns: {', '.join(missing_columns)}")

    weather = weather.copy()
    weather["date"] = weather["timestamp"].dt.normalize()
    group_columns = ["date", "hour"]
    mean_columns = [column for column in measurement_columns if column != "wind_dir_last"]

    if mean_columns:
        hourly = weather.groupby(group_columns, as_index=False)[mean_columns].mean()
    else:
        hourly = weather[group_columns].drop_duplicates().sort_values(group_columns).reset_index(drop=True)

    if "wind_dir_last" in measurement_columns:
        wind_direction = (
            weather.groupby(group_columns)["wind_dir_last"]
            .apply(circular_mean_degrees)
            .reset_index(name="wind_dir_last")
        )
        hourly = hourly.merge(wind_direction, on=group_columns, how="left")

    hourly = hourly[group_columns + measurement_columns]
    season_start = weather["timestamp"].min().normalize()
    season_end = weather["timestamp"].max().normalize()
    return hourly, season_start, season_end


def load_weather_date(
    db_path: str,
    date: datetime.date,
    wind_direction_offset_degrees: float = DEFAULT_WIND_DIRECTION_OFFSET_DEGREES,
) -> pd.DataFrame:
    """Load weather data for a specific date from a single database."""
    conn = sqlite3.connect(db_path)
    try:
        df = pd.read_sql_query(f"SELECT {WEATHER_COLS} FROM conditions", conn)
    finally:
        conn.close()

    if len(df) == 0:
        return pd.DataFrame()

    df["timestamp"] = pd.to_datetime(df["tspc"], unit="s")
    df["wind_dir_last"] = calibrate_wind_direction(
        df["wind_dir_last"],
        offset_degrees=wind_direction_offset_degrees,
    )
    df = df[df["timestamp"].dt.date == date]

    return df
