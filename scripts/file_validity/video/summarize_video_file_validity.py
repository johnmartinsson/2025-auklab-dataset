import argparse
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path
import os
import sys

import yaml

REPO_ROOT = next(parent for parent in Path(__file__).resolve().parents if (parent / 'src').is_dir())
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.common import artifact_path, media_file_start_time, parse_file_location_id


VALID_VIDEO_FILES_PATH = artifact_path('file_validity.valid_video_files')
INVALID_VIDEO_FILES_PATH = artifact_path('file_validity.invalid_video_files')
CONFIG_PATH = REPO_ROOT / 'config/config.yaml'
DEFAULT_START_DATE = '2025-05-19'
DEFAULT_END_DATE = '2025-07-16'


def parse_start_date(value):
    return datetime.fromisoformat(value)


def parse_end_date(value):
    if len(value) == 10:
        return datetime.fromisoformat(value) + timedelta(days=1)
    return datetime.fromisoformat(value)


def load_valid_paths(path):
    with open(path, 'r') as f:
        return [line.strip() for line in f if line.strip()]


def load_invalid_rows(path):
    rows = []
    with open(path, 'r') as f:
        for line in f:
            line = line.strip()
            if not line:
                continue

            file_path, _, reason_text = line.partition(' | ')
            reasons = [reason.strip() for reason in reason_text.split(';') if reason.strip()]
            rows.append({
                'file_path': file_path,
                'reasons': reasons,
            })
    return rows


def row_start_time(row):
    return media_file_start_time(row['file_path'], 'video')


def in_date_range(start_time, start_date, end_date):
    return start_time is not None and start_date <= start_time < end_date


def reason_family(reason):
    if reason.startswith('invalid duration'):
        return 'invalid duration'
    if reason.startswith('error reading video file'):
        return 'error reading video file'
    return reason.split(':', 1)[0]


def load_video_config():
    with open(CONFIG_PATH, 'r') as f:
        return yaml.safe_load(f)['video']


def merge_intervals(intervals):
    merged = []
    for start_time, end_time in sorted(intervals):
        if not merged or start_time > merged[-1][1]:
            merged.append([start_time, end_time])
        elif end_time > merged[-1][1]:
            merged[-1][1] = end_time
    return [(start_time, end_time) for start_time, end_time in merged]


def coverage_gaps(intervals, start_date, end_date):
    gaps = []
    cursor = start_date
    for interval_start, interval_end in merge_intervals(intervals):
        if interval_end <= cursor:
            continue
        if interval_start > cursor:
            gaps.append((cursor, interval_start))
        cursor = max(cursor, interval_end)
    if cursor < end_date:
        gaps.append((cursor, end_date))
    return gaps


def date_ranges(dates):
    ranges = []
    current_start = None
    previous = None
    for day in sorted(dates):
        if current_start is None:
            current_start = day
            previous = day
            continue
        if day == previous + timedelta(days=1):
            previous = day
            continue
        ranges.append((current_start, previous))
        current_start = day
        previous = day
    if current_start is not None:
        ranges.append((current_start, previous))
    return ranges


def format_date_range(start_day, end_day):
    if start_day == end_day:
        return start_day.isoformat()
    return f'{start_day.isoformat()} to {end_day.isoformat()}'


def format_timedelta(delta):
    total_seconds = int(delta.total_seconds())
    days, remainder = divmod(total_seconds, 86400)
    hours, remainder = divmod(remainder, 3600)
    minutes, seconds = divmod(remainder, 60)
    parts = []
    if days:
        parts.append(f'{days} d')
    if hours:
        parts.append(f'{hours} h')
    if minutes:
        parts.append(f'{minutes} min')
    if seconds and not parts:
        parts.append(f'{seconds} s')
    if not parts:
        parts.append('0 s')
    return ' '.join(parts)


def print_valid_range(valid_rows):
    if not valid_rows:
        print('First valid file: none')
        print('Last valid file: none')
        return

    first = min(valid_rows, key=row_start_time)
    last = max(valid_rows, key=row_start_time)
    print(f"First valid file: {row_start_time(first)} | {first['file_path']}")
    print(f"Last valid file: {row_start_time(last)} | {last['file_path']}")


def print_reason_summary(invalid_rows):
    reason_counts = Counter()
    reason_dates = defaultdict(list)
    for row in invalid_rows:
        start_time = row_start_time(row)
        for reason in row['reasons']:
            family = reason_family(reason)
            reason_counts[family] += 1
            if start_time is not None:
                reason_dates[family].append(start_time.date())

    print('Invalid reason summary:')
    if not reason_counts:
        print('  none')
        return

    for family, count in reason_counts.most_common():
        days = reason_dates[family]
        if days:
            ranges = ', '.join(format_date_range(start, end) for start, end in date_ranges(set(days)))
            print(f'  {count} | {family} | clustered on {ranges}')
        else:
            print(f'  {count} | {family} | no parseable dates')


def print_failure_days(invalid_rows):
    failures_by_day = Counter(row_start_time(row).date() for row in invalid_rows if row_start_time(row) is not None)
    print('Invalid files by day:')
    if not failures_by_day:
        print('  none')
        return

    for day, count in failures_by_day.most_common(10):
        print(f'  {day.isoformat()} | {count}')


def intervals_for_rows(valid_rows, duration_seconds):
    intervals = []
    for row in valid_rows:
        start_time = row_start_time(row)
        if start_time is None:
            continue
        intervals.append((start_time, start_time + timedelta(seconds=duration_seconds)))
    return intervals


def source_id(row):
    return parse_file_location_id(row['file_path']) or 'unknown'


def print_global_gaps(valid_rows, duration_seconds, start_date, end_date, minimum_gap_seconds):
    intervals = intervals_for_rows(valid_rows, duration_seconds)
    gaps = [
        (gap_start, gap_end)
        for gap_start, gap_end in coverage_gaps(intervals, start_date, end_date)
        if (gap_end - gap_start).total_seconds() >= minimum_gap_seconds
    ]
    print('Coverage gaps from all valid video intervals:')
    if not gaps:
        print('  none')
        return

    for gap_start, gap_end in gaps[:25]:
        print(f'  {gap_start} to {gap_end} | {format_timedelta(gap_end - gap_start)}')
    if len(gaps) > 25:
        print(f'  ... {len(gaps) - 25} more gaps')


def print_source_gaps(valid_rows, duration_seconds, start_date, end_date, minimum_gap_seconds):
    rows_by_source = defaultdict(list)
    for row in valid_rows:
        rows_by_source[source_id(row)].append(row)

    gap_rows = []
    for source, rows in rows_by_source.items():
        gaps = [
            (gap_start, gap_end)
            for gap_start, gap_end in coverage_gaps(intervals_for_rows(rows, duration_seconds), start_date, end_date)
            if (gap_end - gap_start).total_seconds() >= minimum_gap_seconds
        ]
        for gap_start, gap_end in gaps:
            gap_rows.append({
                'source': source,
                'start': gap_start,
                'end': gap_end,
                'duration': gap_end - gap_start,
            })

    print('Largest coverage gaps by video source:')
    if not gap_rows:
        print('  none')
        return

    for row in sorted(gap_rows, key=lambda item: item['duration'], reverse=True)[:10]:
        print(
            f"  {row['source']} | {row['start']} to {row['end']} | "
            f"{format_timedelta(row['duration'])}"
        )


def print_source_valid_ranges(valid_rows):
    rows_by_source = defaultdict(list)
    for row in valid_rows:
        rows_by_source[source_id(row)].append(row)

    print('Valid files by video source:')
    for source, rows in sorted(rows_by_source.items()):
        first = min(row_start_time(row) for row in rows)
        last = max(row_start_time(row) for row in rows)
        print(f'  {source} | {len(rows)} | {first} to {last}')


def main():
    parser = argparse.ArgumentParser(description='Summarize video file validity for a date range.')
    parser.add_argument('--start-date', default=DEFAULT_START_DATE)
    parser.add_argument('--end-date', default=DEFAULT_END_DATE, help='Inclusive when supplied as YYYY-MM-DD.')
    parser.add_argument('--minimum-gap-seconds', type=float, default=60.0)
    args = parser.parse_args()

    start_date = parse_start_date(args.start_date)
    end_date = parse_end_date(args.end_date)
    video_config = load_video_config()
    duration_seconds = video_config['file_duration_seconds']

    valid_rows = [{'file_path': file_path, 'reasons': []} for file_path in load_valid_paths(VALID_VIDEO_FILES_PATH)]
    invalid_rows = load_invalid_rows(INVALID_VIDEO_FILES_PATH)
    valid_rows = [row for row in valid_rows if in_date_range(row_start_time(row), start_date, end_date)]
    invalid_rows = [row for row in invalid_rows if in_date_range(row_start_time(row), start_date, end_date)]

    print('Video File Validity Summary')
    print(f'Date range: {start_date} to {end_date} (end exclusive)')
    print(f'Valid files: {len(valid_rows)}')
    print(f'Invalid files: {len(invalid_rows)}')
    print_valid_range(valid_rows)
    print_reason_summary(invalid_rows)
    print_failure_days(invalid_rows)
    print_global_gaps(valid_rows, duration_seconds, start_date, end_date, args.minimum_gap_seconds)
    print_source_valid_ranges(valid_rows)
    print_source_gaps(valid_rows, duration_seconds, start_date, end_date, args.minimum_gap_seconds)


if __name__ == '__main__':
    main()