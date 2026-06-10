import sqlite3

import pandas as pd


def load_station_events(db_path: str, year: int = 2025) -> pd.DataFrame:
    """Load per-station breeding events from AukLab.db."""
    conn = sqlite3.connect(db_path)
    try:
        try:
            breeding = pd.read_sql("SELECT * FROM BreedingData", conn)
        except Exception as exc:
            print(f"Warning: Could not read BreedingData table: {exc}")
            breeding = pd.DataFrame()

        try:
            pairyr = pd.read_sql("SELECT PairID, station_id, Yr FROM PairIDYr", conn)
        except Exception as exc:
            print(f"Warning: Could not read PairIDYr table: {exc}")
            pairyr = pd.DataFrame()

        try:
            stations = pd.read_sql("SELECT station_id, station_name FROM StationId", conn)
        except Exception as exc:
            print(f"Warning: Could not read StationId table: {exc}")
            stations = pd.DataFrame()
    finally:
        conn.close()

    if len(breeding) == 0 or len(pairyr) == 0:
        print("Warning: BreedingData or PairIDYr tables are empty")
        return pd.DataFrame()

    pairyr["station_id"] = pd.to_numeric(pairyr["station_id"], errors="coerce")
    pairyr = pairyr[pairyr["Yr"] == year]

    if len(stations) > 0:
        stations["station_id"] = pd.to_numeric(stations["station_id"], errors="coerce")

    df = breeding.merge(pairyr, on="PairID", how="inner")

    if len(stations) > 0:
        df = df.merge(stations, on="station_id", how="left")

    date_cols = [
        "EggDate",
        "HatchDate",
        "ChickGoneDate",
        "EggLossDate",
        "ChickLossDate",
    ]
    for col in date_cols:
        if col in df.columns:
            df[col] = pd.to_datetime(df[col], errors="coerce")

    print(f"Loaded {len(df)} breeding events for year {year}")
    return df