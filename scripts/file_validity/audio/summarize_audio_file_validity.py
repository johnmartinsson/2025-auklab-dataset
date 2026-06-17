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

from src.common import artifact_path, media_file_start_time


VALID_AUDIO_FILES_PATH = artifact_path('file_validity.valid_audio_files')
INVALID_AUDIO_FILES_PATH = artifact_path('file_validity.invalid_audio_files')
VALID_COMPRESSED_AUDIO_FILES_PATH = artifact_path('file_validity.valid_compressed_audio_files')
INVALID_COMPRESSED_AUDIO_FILES_PATH = artifact_path('file_validity.invalid_compressed_audio_files')
CONFIG_PATH = REPO_ROOT / 'config/config.yaml'
DEFAULT_START_DATE = '2025-05-13'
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
    return media_file_start_time(row['file_path'], 'audio')


def in_date_range(start_time, start_date, end_date):
    return start_time is not None and start_date <= start_time < end_date


def reason_family(reason):
    if reason.startswith('invalid prefix'):
        return 'invalid prefix'
    if reason.startswith('invalid size'):
        return 'invalid size'
    if reason.startswith('invalid source'):
        return 'invalid source'
    if reason.startswith('invalid extension'):
        return 'invalid extension'
    if reason.startswith('invalid codec'):
        return 'invalid codec'
    if reason.startswith('invalid duration'):
        return 'invalid duration'
    if reason.startswith('error reading audio file'):
        return 'error reading audio file'
    if reason.startswith('error reading compressed audio file'):
        return 'error reading compressed audio file'
    return reason.split(':', 1)[0]


def load_audio_config():
    with open(CONFIG_PATH, 'r') as f:
        return yaml.safe_load(f)['audio']


def expected_durations_by_prefix(audio_config):
    bytes_per_second = audio_config['n_channels'] * audio_config['sample_rate'] * audio_config['bit_depth'] / 8
    durations = {}
    for prefix, expected_size in audio_config['prefix_and_size']:
        durations[prefix] = round(expected_size / bytes_per_second)
    return durations


def duration_for_path(file_path, durations_by_prefix):
    file_name = os.path.basename(file_path)
    for prefix, duration_seconds in durations_by_prefix.items():
        if file_name.startswith(prefix):
            return duration_seconds
    return None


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


def print_gaps(valid_rows, durations_by_prefix, start_date, end_date, minimum_gap_seconds, title):
    intervals = []
    skipped = 0
    for row in valid_rows:
        start_time = row_start_time(row)
        duration_seconds = duration_for_path(row['file_path'], durations_by_prefix)
        if start_time is None or duration_seconds is None:
            skipped += 1
            continue
        intervals.append((start_time, start_time + timedelta(seconds=duration_seconds)))

    gaps = [
        (gap_start, gap_end)
        for gap_start, gap_end in coverage_gaps(intervals, start_date, end_date)
        if (gap_end - gap_start).total_seconds() >= minimum_gap_seconds
    ]
    print(title)
    if not gaps:
        print('  none')
    else:
        for gap_start, gap_end in gaps[:10]:
            print(f'  {gap_start} to {gap_end} | {format_timedelta(gap_end - gap_start)}')
        if len(gaps) > 10:
            print(f'  ... {len(gaps) - 10} more gaps')
    if skipped:
        print(f'  skipped intervals with unknown duration: {skipped}')


def main():
    parser = argparse.ArgumentParser(description='Summarize audio file validity for a date range.')
    parser.add_argument('--mode', choices=['original', 'compressed'], default='original')
    parser.add_argument('--start-date', default=DEFAULT_START_DATE)
    parser.add_argument('--end-date', default=DEFAULT_END_DATE, help='Inclusive when supplied as YYYY-MM-DD.')
    parser.add_argument('--minimum-gap-seconds', type=float, default=60.0)
    args = parser.parse_args()

    start_date = parse_start_date(args.start_date)
    end_date = parse_end_date(args.end_date)
    audio_config = load_audio_config()
    durations_by_prefix = expected_durations_by_prefix(audio_config)

    if args.mode == 'compressed':
        valid_path = VALID_COMPRESSED_AUDIO_FILES_PATH
        invalid_path = INVALID_COMPRESSED_AUDIO_FILES_PATH
        summary_title = 'Compressed Audio File Validity Summary'
        gap_title = 'Coverage gaps from valid compressed audio intervals:'
    else:
        valid_path = VALID_AUDIO_FILES_PATH
        invalid_path = INVALID_AUDIO_FILES_PATH
        summary_title = 'Audio File Validity Summary'
        gap_title = 'Coverage gaps from valid audio intervals:'

    valid_rows = [{'file_path': file_path, 'reasons': []} for file_path in load_valid_paths(valid_path)]
    invalid_rows = load_invalid_rows(invalid_path)
    valid_rows = [row for row in valid_rows if in_date_range(row_start_time(row), start_date, end_date)]
    invalid_rows = [row for row in invalid_rows if in_date_range(row_start_time(row), start_date, end_date)]

    print(summary_title)
    print(f'Date range: {start_date} to {end_date} (end exclusive)')
    print(f'Valid files: {len(valid_rows)}')
    print(f'Invalid files: {len(invalid_rows)}')
    print_valid_range(valid_rows)
    print_reason_summary(invalid_rows)
    print_failure_days(invalid_rows)
    print_gaps(valid_rows, durations_by_prefix, start_date, end_date, args.minimum_gap_seconds, gap_title)


if __name__ == '__main__':
    main()