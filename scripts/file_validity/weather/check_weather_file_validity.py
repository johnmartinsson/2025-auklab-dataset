import argparse
import glob
import os
import sqlite3
import statistics
import sys
from pathlib import Path

import yaml

REPO_ROOT = next(parent for parent in Path(__file__).resolve().parents if (parent / 'src').is_dir())
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.common import artifact_path, filter_files_by_time_window, parse_config_datetime


RECORD_COUNT_TOLERANCE = 200
VALID_WEATHER_FILES_PATH = artifact_path('file_validity.valid_weather_files')
INVALID_WEATHER_FILES_PATH = artifact_path('file_validity.invalid_weather_files')


def get_weather_file_stats(db_path):
    conn = sqlite3.connect(db_path)
    try:
        rows = conn.execute("SELECT tspc FROM conditions ORDER BY tspc").fetchall()
    finally:
        conn.close()

    timestamps = [row[0] for row in rows]
    record_count = len(timestamps)
    if record_count < 2:
        return record_count, None

    sample_distances = [
        next_timestamp - timestamp
        for timestamp, next_timestamp in zip(timestamps, timestamps[1:])
    ]
    median_sample_distance = statistics.median(sample_distances)

    return record_count, median_sample_distance


def write_weather_files(valid_files, invalid_files):
    VALID_WEATHER_FILES_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(VALID_WEATHER_FILES_PATH, 'w') as f:
        for file_path in valid_files:
            f.write(file_path + '\n')

    INVALID_WEATHER_FILES_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(INVALID_WEATHER_FILES_PATH, 'w') as f:
        for file_path, reasons in invalid_files:
            f.write(file_path + ' | ' + '; '.join(reasons) + '\n')


def parse_date_window(args):
    start_time = parse_config_datetime(args.start_date) if args.start_date else None
    end_time = parse_config_datetime(args.end_date, is_end=True) if args.end_date else None
    return start_time, end_time


def date_filter_enabled(start_time, end_time):
    return start_time is not None or end_time is not None


def main():
    parser = argparse.ArgumentParser(description='Check weather file validity.')
    parser.add_argument('--start-date', help='Only validate weather files whose date is on or after this date.')
    parser.add_argument('--end-date', help='Only validate weather files whose date is on or before this date.')
    args = parser.parse_args()
    start_time, end_time = parse_date_window(args)

    with open('config/config.yaml', 'r') as f:
        config = yaml.safe_load(f)
        weather_root = config['weather']['weather_root']

    print(f"Weather root directory: {weather_root}")
    if date_filter_enabled(start_time, end_time):
        print(f"Date window: {start_time} to {end_time}")

    db_files = sorted(glob.glob(os.path.join(weather_root, "**", "*_weatherlink.db"), recursive=True))
    if date_filter_enabled(start_time, end_time):
        db_files, skipped_without_timestamp, skipped_outside_window = filter_files_by_time_window(
            db_files,
            'weather',
            start_time=start_time,
            end_time=end_time,
        )
        if skipped_without_timestamp:
            print(f"Skipped weather files without parseable dates: {len(skipped_without_timestamp)}")
        if skipped_outside_window:
            print(f"Skipped weather files outside date window: {len(skipped_outside_window)}")

    if not db_files:
        raise FileNotFoundError(f"No *_weatherlink.db files found under {weather_root}")

    print(f"Found {len(db_files)} weather databases. Checking...")

    file_stats = []
    for db_file in db_files:
        record_count, median_sample_distance = get_weather_file_stats(db_file)
        file_stats.append({
            'file_path': db_file,
            'record_count': record_count,
            'median_sample_distance': median_sample_distance,
        })

    median_record_count = statistics.median(
        file_stat['record_count'] for file_stat in file_stats
    )
    min_valid_records = median_record_count - RECORD_COUNT_TOLERANCE
    max_valid_records = median_record_count + RECORD_COUNT_TOLERANCE

    print(f"Median records per weather database: {median_record_count:g}")
    print(f"Valid record range: {min_valid_records:g} to {max_valid_records:g}")
    print("Expected median sample distance: 1 second")

    valid_files = []
    invalid_files = []
    for file_stat in file_stats:
        reasons = []
        record_count = file_stat['record_count']
        median_sample_distance = file_stat['median_sample_distance']

        if not min_valid_records <= record_count <= max_valid_records:
            reasons.append(
                f"invalid record count: expected {min_valid_records:g} to {max_valid_records:g}, got {record_count}"
            )
        if median_sample_distance != 1:
            reasons.append(
                f"invalid median sample distance: expected 1 second, got {median_sample_distance} seconds"
            )

        is_valid = len(reasons) == 0

        print(
            f"{file_stat['file_path']}: "
            f"{record_count} records, "
            f"median sample distance {median_sample_distance} seconds, "
            f"{'valid' if is_valid else 'invalid'}"
        )

        if is_valid:
            valid_files.append(file_stat['file_path'])
        else:
            invalid_files.append((file_stat['file_path'], reasons))

    write_weather_files(valid_files, invalid_files)

    print(f"Valid weather files: {len(valid_files)}")
    print(f"Invalid weather files: {len(invalid_files)}")
    print(f"Wrote {VALID_WEATHER_FILES_PATH} and {INVALID_WEATHER_FILES_PATH}")


if __name__ == "__main__":
    main()