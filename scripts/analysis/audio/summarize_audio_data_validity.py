import argparse
import csv
import sys
from collections import Counter, defaultdict
from pathlib import Path

REPO_ROOT = next(parent for parent in Path(__file__).resolve().parents if (parent / 'src').is_dir())
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.common import artifact_path


def parse_int(value, default=0):
    if value in (None, ''):
        return default
    return int(float(value))


def parse_float(value, default=0.0):
    if value in (None, ''):
        return default
    return float(value)


def parse_bool(value):
    return str(value).lower() == 'true'


def parse_float_list(value):
    if not value:
        return []
    return [float(item) for item in value.split(';') if item != '']


def read_rows(csv_path):
    with open(csv_path, 'r', newline='') as f:
        return list(csv.DictReader(f))


def ok_rows(rows):
    return [row for row in rows if row.get('status') == 'ok']


def failed_rows(rows):
    return [row for row in rows if row.get('status') != 'ok']


def channel_entries(rows, field, absolute=False):
    entries = []
    for row in rows:
        for channel, value in enumerate(parse_float_list(row.get(field)), start=1):
            entries.append({
                'row': row,
                'channel': channel,
                'value': value,
                'sort_value': abs(value) if absolute else value,
            })
    return entries


def top_channel_entries(rows, field, count, absolute=False):
    entries = channel_entries(rows, field, absolute=absolute)
    return sorted(entries, key=lambda entry: entry['sort_value'], reverse=True)[:count]


def max_channel_entry(rows, field, absolute=False):
    entries = top_channel_entries(rows, field, 1, absolute=absolute)
    return entries[0] if entries else None


def file_label(row):
    return row.get('file_name') or Path(row.get('file_path', '')).name


def format_seconds(sample_count, sample_rate):
    return f"{sample_count / sample_rate:.3f} s"


def print_overall_summary(rows, valid_rows, bad_rows, sample_rate):
    print('Audio Data Validity Summary')
    print(f"Rows: {len(rows)}")
    print(f"OK files: {len(valid_rows)}")
    print(f"Failed files: {len(bad_rows)}")
    print(f"Sample rate for run-length seconds: {sample_rate:g} Hz")
    print()


def print_maxima(valid_rows, sample_rate):
    print('Max Summary')
    if not valid_rows:
        print('No OK rows to summarize.')
        print()
        return

    silent_entry = max_channel_entry(valid_rows, 'near_silent_by_channel')
    flat_entry = max_channel_entry(valid_rows, 'near_identical_by_channel')
    dc_entry = max_channel_entry(valid_rows, 'dc_offset_by_channel', absolute=True)
    headroom_entry = max_channel_entry(valid_rows, 'float_headroom_by_channel')

    silent_samples = int(silent_entry['value'])
    flat_samples = int(flat_entry['value'])
    dc_offset = dc_entry['value']
    headroom_count = int(headroom_entry['value'])

    print(f"Max near-silent run: {silent_samples} samples ({format_seconds(silent_samples, sample_rate)}) in {file_label(silent_entry['row'])}, channel {silent_entry['channel']}")
    print(f"Max near-identical run: {flat_samples} samples ({format_seconds(flat_samples, sample_rate)}) in {file_label(flat_entry['row'])}, channel {flat_entry['channel']}")
    print(f"Max absolute DC offset: {abs(dc_offset):.6g} in {file_label(dc_entry['row'])}, channel {dc_entry['channel']} ({dc_offset:.6g})")
    print(f"Max float headroom samples: {headroom_count} in {file_label(headroom_entry['row'])}, channel {headroom_entry['channel']}")
    print()


def print_top_channel_section(title, entries, value_type, sample_rate=None):
    print(title)
    if not entries:
        print('None')
        print()
        return

    for index, entry in enumerate(entries, start=1):
        row = entry['row']
        value = entry['value']
        if value_type == 'run':
            value_text = f"{int(value)} samples ({format_seconds(value, sample_rate)})"
        elif value_type == 'dc_offset':
            value_text = f"{abs(value):.6g} ({value:.6g})"
        else:
            value_text = f"{int(value)}"
        print(f"{index}. {value_text} - {file_label(row)}, channel {entry['channel']}")
    print()


def threshold_hits(row, args):
    hits = []

    for channel, value in enumerate(parse_float_list(row.get('near_silent_by_channel')), start=1):
        samples = int(value)
        if samples >= args.near_silent_samples:
            hits.append({
                'check': 'Near-silent run',
                'channel': channel,
                'reason': f"near-silent run {samples} samples ({format_seconds(samples, args.sample_rate)}) on channel {channel}",
            })

    for channel, value in enumerate(parse_float_list(row.get('near_identical_by_channel')), start=1):
        samples = int(value)
        if samples >= args.flatness_samples:
            hits.append({
                'check': 'Near-identical run',
                'channel': channel,
                'reason': f"near-identical run {samples} samples ({format_seconds(samples, args.sample_rate)}) on channel {channel}",
            })

    for channel, value in enumerate(parse_float_list(row.get('dc_offset_by_channel')), start=1):
        if abs(value) >= args.dc_offset_threshold:
            hits.append({
                'check': 'DC offset',
                'channel': channel,
                'reason': f"DC offset {abs(value):.6g} ({value:.6g}) on channel {channel}",
            })

    if parse_bool(row.get('has_meaningful_dc_offset')) and not any(hit['check'] == 'DC offset' for hit in hits):
        hits.append({
            'check': 'DC offset',
            'channel': None,
            'reason': f"DC offset {parse_float(row.get('max_abs_dc_offset')):.6g}",
        })

    for channel, value in enumerate(parse_float_list(row.get('float_headroom_by_channel')), start=1):
        samples = int(value)
        if samples >= args.float_headroom_samples:
            hits.append({
                'check': 'Float headroom',
                'channel': channel,
                'reason': f"float headroom samples {samples} on channel {channel}",
            })

    return hits


def threshold_reasons(row, args):
    return [hit['reason'] for hit in threshold_hits(row, args)]


def format_channel_distribution(channel_counts):
    if not channel_counts:
        return 'None'

    labels = []
    for channel, count in sorted(channel_counts.items(), key=lambda item: (item[0] is None, item[0] or 0)):
        channel_label = 'unknown channel' if channel is None else f"channel {channel}"
        labels.append(f"{channel_label}: {count}")
    return ', '.join(labels)


def print_failed_rows(rows):
    print('Failed Files')
    if not rows:
        print('None')
        print()
        return

    for row in rows:
        print(f"- {file_label(row)}: {row.get('error', '')}")
    print()


def print_threshold_rows(valid_rows, args):
    print('Files Exceeding Thresholds')
    print(f"Near-silent threshold: {args.near_silent_samples} samples ({format_seconds(args.near_silent_samples, args.sample_rate)})")
    print(f"Near-identical threshold: {args.flatness_samples} samples ({format_seconds(args.flatness_samples, args.sample_rate)})")
    print(f"DC offset threshold: {args.dc_offset_threshold:g}")
    print(f"Float headroom threshold: {args.float_headroom_samples} samples")

    file_counts = Counter()
    channel_counts = defaultdict(Counter)
    flagged_rows = []
    passing_file_count = 0

    for row in valid_rows:
        hits = threshold_hits(row, args)
        if not hits:
            passing_file_count += 1
            continue

        flagged_rows.append((row, [hit['reason'] for hit in hits]))
        for check in {hit['check'] for hit in hits}:
            file_counts[check] += 1
        for hit in hits:
            channel_counts[hit['check']][hit['channel']] += 1

    print()
    print('Threshold Summary')
    print(f"Files passing all threshold checks: {passing_file_count}")
    for check in ['Near-silent run', 'Near-identical run', 'DC offset', 'Float headroom']:
        print(f"{check}: {file_counts[check]} files; channels: {format_channel_distribution(channel_counts[check])}")

    print()
    print('Flagged File Details')

    if not flagged_rows:
        print('None')
        print()
        return

    for row, reasons in flagged_rows:
        print(f"- {file_label(row)}")
        print(f"  path: {row.get('file_path', '')}")
        print(f"  reasons: {', '.join(reasons)}")
    print()


def main():
    parser = argparse.ArgumentParser(description='Summarize audio_data_validity.csv results.')
    parser.add_argument('csv_path', nargs='?', default=artifact_path('analysis.audio_data_validity'))
    parser.add_argument('--sample-rate', type=float, default=48000)
    parser.add_argument('--top-count', type=int, default=10)
    parser.add_argument('--near-silent-seconds', type=float, default=5.0)
    parser.add_argument('--flatness-seconds', type=float, default=1.0)
    parser.add_argument('--dc-offset-threshold', type=float, default=0.01)
    parser.add_argument('--float-headroom-samples', type=int, default=1)
    args = parser.parse_args()

    args.near_silent_samples = int(args.near_silent_seconds * args.sample_rate)
    args.flatness_samples = int(args.flatness_seconds * args.sample_rate)

    rows = read_rows(args.csv_path)
    valid_rows = ok_rows(rows)
    bad_rows = failed_rows(rows)

    print_overall_summary(rows, valid_rows, bad_rows, args.sample_rate)
    print_maxima(valid_rows, args.sample_rate)
    print_top_channel_section('Top Near-Silent Runs', top_channel_entries(valid_rows, 'near_silent_by_channel', args.top_count), 'run', args.sample_rate)
    print_top_channel_section('Top Near-Identical Runs', top_channel_entries(valid_rows, 'near_identical_by_channel', args.top_count), 'run', args.sample_rate)
    print_top_channel_section('Top Absolute DC Offsets', top_channel_entries(valid_rows, 'dc_offset_by_channel', args.top_count, absolute=True), 'dc_offset')
    print_top_channel_section('Top Float Headroom Counts', top_channel_entries(valid_rows, 'float_headroom_by_channel', args.top_count), 'count')
    print_failed_rows(bad_rows)
    print_threshold_rows(valid_rows, args)


if __name__ == "__main__":
    main()