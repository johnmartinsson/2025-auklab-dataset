import argparse
import importlib
import os
import time
import sys
from datetime import timedelta
from pathlib import Path

REPO_ROOT = next(parent for parent in Path(__file__).resolve().parents if (parent / 'src').is_dir())
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.common import artifact_path
from src.data_analysis.audio import compute_soundscape_indices
from src.data_loading.audio import AudioLoader


METADATA_COLUMNS = [
    'status',
    'error',
    'file_path',
    'file_name',
    'file_start_time',
    'window_start_time',
    'window_index',
    'window_seconds',
    'channel',
    'audio_backend',
    'decode_seconds',
    'analysis_seconds',
]
DEFAULT_MANIFEST_PATH = artifact_path('release_manifests.compressed_audio_manifest')
DEFAULT_OUTPUT_PARQUET = artifact_path('analysis.audio_maad_soundscape')


def select_audio_rows(loader, args):
    if not args.file_paths:
        return loader.random_sample(args.file_count, seed=args.seed).rows

    requested_paths = {os.path.abspath(file_path) for file_path in args.file_paths}
    selected_rows = [row for row in loader if os.path.abspath(row['file_path']) in requested_paths]
    selected_paths = {os.path.abspath(row['file_path']) for row in selected_rows}
    missing_paths = sorted(requested_paths - selected_paths)
    if missing_paths:
        raise ValueError('File path not found in manifest: ' + ', '.join(missing_paths))

    return selected_rows


def parse_channels(channel_text, channel_count):
    if channel_text == 'all':
        return list(range(1, channel_count + 1))

    channels = [int(channel.strip()) for channel in channel_text.split(',')]
    for channel in channels:
        if channel < 1 or channel > channel_count:
            raise ValueError(f"Channel {channel} is outside available range 1-{channel_count}")
    return channels


def make_error_row(row, error):
    return {
        'status': 'failed',
        'error': str(error),
        'file_path': row['file_path'],
        'file_name': row['file_name'],
        'file_start_time': row['start_time'],
        'window_start_time': None,
        'window_index': None,
        'window_seconds': None,
        'channel': None,
        'audio_backend': None,
        'decode_seconds': None,
        'analysis_seconds': None,
    }


def analyze_file(loader, row, args):
    rows = []
    audio, sample_rate, backend, decode_seconds = loader.load_file(row, backend=args.audio_backend)
    channels = parse_channels(args.channels, audio.shape[1])

    for window_index, window in enumerate(loader.iter_loaded_windows(audio, sample_rate, args.window_seconds, show_progress=args.show_window_progress)):
        window_start_time = row['start_time'] + timedelta(seconds=window_index * args.window_seconds)
        for channel in channels:
            started_at = time.perf_counter()
            metrics = compute_soundscape_indices(window, sample_rate, channel=channel, nperseg=args.nperseg)
            output_row = {
                'status': 'ok',
                'error': '',
                'file_path': row['file_path'],
                'file_name': row['file_name'],
                'file_start_time': row['start_time'],
                'window_start_time': window_start_time,
                'window_index': window_index,
                'window_seconds': args.window_seconds,
                'channel': channel,
                'audio_backend': backend,
                'decode_seconds': decode_seconds,
                'analysis_seconds': time.perf_counter() - started_at,
            }
            output_row.update(metrics)
            rows.append(output_row)

    return rows


def order_columns(dataframe):
    metric_columns = [column for column in dataframe.columns if column not in METADATA_COLUMNS]
    return dataframe[METADATA_COLUMNS + metric_columns]


def main():
    parser = argparse.ArgumentParser(description='Run MAAD soundscape-index analysis on audio windows.')
    parser.add_argument('--manifest-path', type=Path, default=DEFAULT_MANIFEST_PATH)
    parser.add_argument('--output-parquet', type=Path, default=DEFAULT_OUTPUT_PARQUET)
    parser.add_argument('--file-paths', nargs='+', help='Analyze these manifest file paths instead of a random sample.')
    parser.add_argument('--file-count', type=int, default=10)
    parser.add_argument('--seed', type=int, default=2025)
    parser.add_argument('--audio-backend', choices=['auto', 'soundfile', 'ffmpeg'], default='auto')
    parser.add_argument('--window-seconds', type=float, default=5.0)
    parser.add_argument('--channels', default='all', help="Comma-separated 1-based channels, or 'all'. Default: all")
    parser.add_argument('--nperseg', type=int, default=1024)
    parser.add_argument('--show-window-progress', action='store_true')
    args = parser.parse_args()

    loader = AudioLoader(args.manifest_path)
    selected_rows = select_audio_rows(loader, args)
    selected_loader = AudioLoader(args.manifest_path, rows=selected_rows)
    output_rows = []
    success_count = 0
    failure_count = 0

    for row in selected_loader.progress(selected_loader.rows, show_progress=True, desc='Audio files'):
        try:
            output_rows.extend(analyze_file(selected_loader, row, args))
            success_count += 1
        except Exception as exc:
            output_rows.append(make_error_row(row, exc))
            failure_count += 1

    pd = importlib.import_module('pandas')
    dataframe = pd.DataFrame(output_rows)
    if not dataframe.empty:
        dataframe = order_columns(dataframe)
    args.output_parquet.parent.mkdir(parents=True, exist_ok=True)
    dataframe.to_parquet(args.output_parquet, index=False)

    print(f"Manifest: {args.manifest_path}")
    print(f"Output parquet: {args.output_parquet}")
    print(f"Files requested: {len(selected_rows)}")
    print(f"Files analyzed successfully: {success_count}")
    print(f"Files failed: {failure_count}")
    print(f"Rows written: {len(dataframe)}")


if __name__ == "__main__":
    main()