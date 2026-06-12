import argparse
import csv
import importlib
import math
import random
import subprocess
import sys
import time
from pathlib import Path

REPO_ROOT = next(parent for parent in Path(__file__).resolve().parents if (parent / 'src').is_dir())
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.common import artifact_path


DEFAULT_MANIFEST_PATH = artifact_path('release_manifests.main_data_audio_manifest')
DEFAULT_OUTPUT_PARQUET = artifact_path('analysis.audio_maad_soundscape')
DEFAULT_BATCH_DIR = artifact_path('analysis.audio_maad_soundscape_batches')


def read_manifest_rows(manifest_path):
    with open(manifest_path, 'r', newline='') as f:
        return list(csv.DictReader(f))


def sample_rows(rows, file_count, seed):
    random_generator = random.Random(seed)
    return random_generator.sample(rows, min(file_count, len(rows)))


def split_batches(rows, process_count):
    if not rows:
        return []

    batch_size = math.ceil(len(rows) / process_count)
    return [rows[index:index + batch_size] for index in range(0, len(rows), batch_size)]


def prepare_output_paths(output_parquet, batch_dir, overwrite):
    output_path = Path(output_parquet)
    batch_path = Path(batch_dir)

    if output_path.exists():
        if not overwrite:
            raise FileExistsError(f"Output parquet already exists. Use --overwrite to replace it: {output_parquet}")
        output_path.unlink()

    batch_path.mkdir(parents=True, exist_ok=True)
    if overwrite:
        for path in list(batch_path.glob('batch_*.parquet')) + list(batch_path.glob('batch_*.log')):
            path.unlink()

    return output_path, batch_path


def make_batch_command(args, batch_rows, batch_parquet):
    command = [
        sys.executable,
        str(Path(__file__).resolve().parent / 'run_audio_maad_analysis.py'),
        '--manifest-path', str(args.manifest_path),
        '--output-parquet', str(batch_parquet),
        '--audio-backend', args.audio_backend,
        '--window-seconds', str(args.window_seconds),
        '--channels', args.channels,
        '--nperseg', str(args.nperseg),
        '--file-paths',
    ]
    command.extend(row['file_path'] for row in batch_rows)
    return command


def run_batches(args, batches, batch_dir):
    processes = []
    started_at = time.perf_counter()

    for batch_number, batch_rows in enumerate(batches, start=1):
        batch_parquet = batch_dir / f'batch_{batch_number:03d}.parquet'
        batch_log = batch_dir / f'batch_{batch_number:03d}.log'
        command = make_batch_command(args, batch_rows, batch_parquet)
        log_file = open(batch_log, 'w')
        process = subprocess.Popen(command, stdout=log_file, stderr=subprocess.STDOUT, cwd=REPO_ROOT)
        processes.append((batch_number, process, log_file, batch_parquet, batch_log, len(batch_rows)))
        print(f"Started batch {batch_number}/{len(batches)}: {len(batch_rows)} files -> {batch_parquet}")

    failed_batches = []
    for batch_number, process, log_file, batch_parquet, batch_log, file_count in processes:
        return_code = process.wait()
        log_file.close()
        if return_code == 0:
            print(f"Finished batch {batch_number}: {file_count} files")
        else:
            failed_batches.append((batch_number, return_code, batch_log))
            print(f"Failed batch {batch_number}: exit {return_code}; see {batch_log}")

    return failed_batches, time.perf_counter() - started_at


def merge_batch_parquets(batch_parquets, output_parquet):
    pd = importlib.import_module('pandas')
    dataframes = [pd.read_parquet(batch_parquet) for batch_parquet in batch_parquets]
    if dataframes:
        merged = pd.concat(dataframes, ignore_index=True)
    else:
        merged = pd.DataFrame()
    merged.to_parquet(output_parquet, index=False)
    return len(merged)


def main():
    parser = argparse.ArgumentParser(description='Run MAAD soundscape-index analysis in parallel batches.')
    parser.add_argument('--manifest-path', type=Path, default=DEFAULT_MANIFEST_PATH)
    parser.add_argument('--output-parquet', type=Path, default=DEFAULT_OUTPUT_PARQUET)
    parser.add_argument('--batch-dir', type=Path, default=DEFAULT_BATCH_DIR)
    parser.add_argument('--file-count', type=int, default=200)
    parser.add_argument('--process-count', type=int, default=8)
    parser.add_argument('--seed', type=int, default=2025)
    parser.add_argument('--audio-backend', choices=['auto', 'soundfile', 'ffmpeg'], default='auto')
    parser.add_argument('--window-seconds', type=float, default=5.0)
    parser.add_argument('--channels', default='all', help="Comma-separated 1-based channels, or 'all'. Default: all")
    parser.add_argument('--nperseg', type=int, default=1024)
    parser.add_argument('--overwrite', action='store_true')
    args = parser.parse_args()

    if args.file_count < 1:
        raise ValueError('--file-count must be at least 1')
    if args.process_count < 1:
        raise ValueError('--process-count must be at least 1')

    output_parquet, batch_dir = prepare_output_paths(args.output_parquet, args.batch_dir, args.overwrite)
    rows = read_manifest_rows(args.manifest_path)
    sampled_rows = sample_rows(rows, args.file_count, args.seed)
    batches = split_batches(sampled_rows, args.process_count)
    batch_parquets = [batch_dir / f'batch_{batch_number:03d}.parquet' for batch_number in range(1, len(batches) + 1)]

    print(f"Manifest: {args.manifest_path}")
    print(f"Files sampled: {len(sampled_rows)}")
    print(f"Seed: {args.seed}")
    print(f"Processes: {len(batches)}")
    print(f"Audio backend: {args.audio_backend}")
    print(f"Channels: {args.channels}")

    failed_batches, elapsed_seconds = run_batches(args, batches, batch_dir)
    if failed_batches:
        raise SystemExit('One or more batches failed; not merging output parquet files.')

    row_count = merge_batch_parquets(batch_parquets, output_parquet)

    print(f"Merged output parquet: {output_parquet}")
    print(f"Batch directory: {batch_dir}")
    print(f"Rows written: {row_count}")
    print(f"Elapsed seconds: {elapsed_seconds:.1f}")


if __name__ == "__main__":
    main()