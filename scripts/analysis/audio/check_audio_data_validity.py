import argparse
import csv
import os
import time
import sys
from pathlib import Path

REPO_ROOT = next(parent for parent in Path(__file__).resolve().parents if (parent / 'src').is_dir())
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.common import artifact_path
from src.data_analysis.audio import AudioQualityStats
from src.data_loading.audio import AudioLoader


CSV_FIELDS = [
    'status',
    'error',
    'file_path',
    'file_name',
    'start_time',
    'audio_backend',
    'decode_seconds',
    'analysis_seconds',
    'total_seconds',
    'window_count',
    'sample_count',
    'channel_count',
    'max_consecutive_near_silent_samples',
    'max_consecutive_near_identical_samples',
    'max_abs_dc_offset',
    'has_meaningful_dc_offset',
    'float_headroom_sample_count',
    'near_silent_by_channel',
    'near_identical_by_channel',
    'dc_offset_by_channel',
    'float_headroom_by_channel',
]
DEFAULT_MANIFEST_PATH = artifact_path('release_manifests.compressed_audio_manifest')
DEFAULT_OUTPUT_CSV = artifact_path('analysis.audio_data_validity')


def format_values(values):
    return ';'.join(str(value) for value in values)


def check_audio_file(loader, row, args):
    started_at = time.perf_counter()
    stats = AudioQualityStats(
        near_silence_threshold=args.near_silence_threshold,
        flatness_threshold=args.flatness_threshold,
        dc_offset_threshold=args.dc_offset_threshold,
    )

    audio, sample_rate, backend, decode_seconds = loader.load_file(row, backend=args.audio_backend)
    analysis_started_at = time.perf_counter()

    for window in loader.iter_loaded_windows(audio, sample_rate, window_seconds=args.window_seconds, show_progress=True):
        stats.update(window)

    analysis_seconds = time.perf_counter() - analysis_started_at
    total_seconds = time.perf_counter() - started_at
    summary = stats.summary()
    summary['audio_backend'] = backend
    summary['decode_seconds'] = decode_seconds
    summary['analysis_seconds'] = analysis_seconds
    summary['total_seconds'] = total_seconds

    return make_csv_row(row, summary)


def make_csv_row(row, summary, status='ok', error=''):
    return {
        'status': status,
        'error': error,
        'file_path': row['file_path'],
        'file_name': row['file_name'],
        'start_time': row['start_time'],
        'audio_backend': summary.get('audio_backend', ''),
        'decode_seconds': summary.get('decode_seconds', ''),
        'analysis_seconds': summary.get('analysis_seconds', ''),
        'total_seconds': summary.get('total_seconds', ''),
        'window_count': summary.get('window_count', ''),
        'sample_count': summary.get('sample_count', ''),
        'channel_count': summary.get('channel_count', ''),
        'max_consecutive_near_silent_samples': summary.get('max_consecutive_near_silent_samples', ''),
        'max_consecutive_near_identical_samples': summary.get('max_consecutive_near_identical_samples', ''),
        'max_abs_dc_offset': summary.get('max_abs_dc_offset', ''),
        'has_meaningful_dc_offset': summary.get('has_meaningful_dc_offset', ''),
        'float_headroom_sample_count': summary.get('float_headroom_sample_count', ''),
        'near_silent_by_channel': format_values(summary.get('near_silent_by_channel', [])),
        'near_identical_by_channel': format_values(summary.get('near_identical_by_channel', [])),
        'dc_offset_by_channel': format_values(summary.get('dc_offset_by_channel', [])),
        'float_headroom_by_channel': format_values(summary.get('float_headroom_by_channel', [])),
    }


def failed_csv_row(row, exc):
    return make_csv_row(row, {}, status='failed', error=str(exc))


def select_audio_rows(loader, args):
    if not args.file_paths:
        return loader.random_sample(args.file_count, seed=args.seed)

    requested_paths = {os.path.abspath(file_path) for file_path in args.file_paths}
    selected_rows = [row for row in loader if os.path.abspath(row['file_path']) in requested_paths]
    selected_paths = {os.path.abspath(row['file_path']) for row in selected_rows}
    missing_paths = sorted(requested_paths - selected_paths)
    if missing_paths:
        raise ValueError('File path not found in manifest: ' + ', '.join(missing_paths))

    return selected_rows


def output_needs_header(output_csv):
    if not os.path.exists(output_csv) or os.path.getsize(output_csv) == 0:
        return True

    with open(output_csv, 'r', newline='') as f:
        header = next(csv.reader(f), [])
    if header != CSV_FIELDS:
        raise ValueError(f"Existing output CSV has different columns. Use a new --output-csv path: {output_csv}")

    return False


def check_audio_files(args):
    loader = AudioLoader(args.manifest_path)
    rows = select_audio_rows(loader, args)
    success_count = 0
    failure_count = 0

    write_header = output_needs_header(args.output_csv)
    args.output_csv.parent.mkdir(parents=True, exist_ok=True)
    with open(args.output_csv, 'a', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDS)
        if write_header:
            writer.writeheader()

        for row in loader.progress(rows, show_progress=True, desc='Audio files'):
            try:
                output_row = check_audio_file(loader, row, args)
                success_count += 1
            except Exception as exc:
                output_row = failed_csv_row(row, exc)
                failure_count += 1

            writer.writerow(output_row)
            f.flush()

    return success_count, failure_count


def main():
    parser = argparse.ArgumentParser(description='Run a simple audio data validity check on random files.')
    parser.add_argument('--manifest-path', type=Path, default=DEFAULT_MANIFEST_PATH)
    parser.add_argument('--output-csv', type=Path, default=DEFAULT_OUTPUT_CSV)
    parser.add_argument('--file-paths', nargs='+', help='Check these manifest file paths instead of a random sample.')
    parser.add_argument('--audio-backend', choices=['auto', 'soundfile', 'ffmpeg'], default='auto')
    parser.add_argument('--window-seconds', type=float, default=5.0)
    parser.add_argument('--file-count', type=int, default=10)
    parser.add_argument('--seed', type=int, default=2025)
    parser.add_argument('--near-silence-threshold', type=float, default=1e-4)
    parser.add_argument('--flatness-threshold', type=float, default=1e-7)
    parser.add_argument('--dc-offset-threshold', type=float, default=0.01)
    args = parser.parse_args()

    success_count, failure_count = check_audio_files(args)

    print(f"Manifest: {args.manifest_path}")
    print(f"Output CSV: {args.output_csv}")
    if args.file_paths:
        print(f"Explicit files requested: {len(args.file_paths)}")
    else:
        print(f"Random files requested: {args.file_count}")
    print(f"Audio backend: {args.audio_backend}")
    print(f"Files checked successfully: {success_count}")
    print(f"Files failed: {failure_count}")
    print(f"Window seconds: {args.window_seconds:g}")


if __name__ == "__main__":
    main()