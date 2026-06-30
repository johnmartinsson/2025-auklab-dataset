import argparse
import csv
import math
import os
import random
import subprocess
import sys
import time
from pathlib import Path

REPO_ROOT = next(parent for parent in Path(__file__).resolve().parents if (parent / 'src').is_dir())
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from check_audio_data_validity import CSV_FIELDS
from src.common import artifact_path


DEFAULT_MANIFEST_PATH = artifact_path('release_manifests.compressed_audio_manifest')
DEFAULT_OUTPUT_CSV = artifact_path('analysis.audio_data_validity')
DEFAULT_BATCH_DIR = artifact_path('analysis.audio_data_validity_batches')


def read_manifest_rows(manifest_path):
    with open(manifest_path, 'r', newline='') as f:
        return list(csv.DictReader(f))


def sample_rows(rows, file_count, seed):
    random_generator = random.Random(seed)
    return random_generator.sample(rows, min(file_count, len(rows)))


def read_output_rows(output_csv):
    output_path = Path(output_csv)
    if not output_path.exists() or output_path.stat().st_size == 0:
        return []

    with open(output_path, 'r', newline='') as f:
        reader = csv.DictReader(f)
        if reader.fieldnames != CSV_FIELDS:
            raise ValueError(f"Existing output CSV has different columns: {output_csv}")
        return list(reader)


def analyzed_file_paths(rows):
    return {
        os.path.abspath(row['file_path'])
        for row in rows
        if row.get('file_path')
    }


def remaining_rows(rows, existing_rows):
    analyzed_paths = analyzed_file_paths(existing_rows)
    return [row for row in rows if os.path.abspath(row['file_path']) not in analyzed_paths]


def count_statuses(rows):
    success_count = 0
    failure_count = 0

    for row in rows:
        if row.get('status') == 'ok':
            success_count += 1
        else:
            failure_count += 1

    return success_count, failure_count


def split_batches(rows, process_count):
    if not rows:
        return []

    batch_size = math.ceil(len(rows) / process_count)
    return [rows[index:index + batch_size] for index in range(0, len(rows), batch_size)]


def prepare_output_paths(output_csv, batch_dir, overwrite, resume):
    output_path = Path(output_csv)
    batch_path = Path(batch_dir)

    if output_path.exists():
        if overwrite:
            output_path.unlink()
        elif not resume:
            raise FileExistsError(f"Output CSV already exists. Use --overwrite to replace it: {output_csv}")

    batch_path.mkdir(parents=True, exist_ok=True)
    for path in list(batch_path.glob('batch_*.csv')) + list(batch_path.glob('batch_*.log')):
        path.unlink()

    return output_path, batch_path


def make_batch_command(args, batch_rows, batch_csv):
    command = [
        sys.executable,
        str(Path(__file__).resolve().parent / 'check_audio_data_validity.py'),
        '--manifest-path', str(args.manifest_path),
        '--output-csv', str(batch_csv),
        '--audio-backend', args.audio_backend,
        '--window-seconds', str(args.window_seconds),
        '--near-silence-threshold', str(args.near_silence_threshold),
        '--flatness-threshold', str(args.flatness_threshold),
        '--dc-offset-threshold', str(args.dc_offset_threshold),
    ]

    command.append('--file-paths')
    command.extend(row['file_path'] for row in batch_rows)

    return command


def run_batches(args, batches, batch_dir):
    processes = []
    started_at = time.perf_counter()

    for batch_number, batch_rows in enumerate(batches, start=1):
        batch_csv = batch_dir / f'batch_{batch_number:03d}.csv'
        batch_log = batch_dir / f'batch_{batch_number:03d}.log'
        command = make_batch_command(args, batch_rows, batch_csv)
        log_file = open(batch_log, 'w')
        process = subprocess.Popen(command, stdout=log_file, stderr=subprocess.STDOUT, cwd=REPO_ROOT)
        processes.append((batch_number, process, log_file, batch_csv, batch_log, len(batch_rows)))
        print(f"Started batch {batch_number}/{len(batches)}: {len(batch_rows)} files -> {batch_csv}")

    failed_batches = []
    for batch_number, process, log_file, batch_csv, batch_log, file_count in processes:
        return_code = process.wait()
        log_file.close()
        if return_code == 0:
            print(f"Finished batch {batch_number}: {file_count} files")
        else:
            failed_batches.append((batch_number, return_code, batch_log))
            print(f"Failed batch {batch_number}: exit {return_code}; see {batch_log}")

    elapsed_seconds = time.perf_counter() - started_at
    return failed_batches, elapsed_seconds


def merge_batch_csvs(batch_csvs, output_csv, existing_rows=None):
    existing_rows = existing_rows or []
    success_count, failure_count = count_statuses(existing_rows)

    with open(output_csv, 'w', newline='') as output_file:
        writer = csv.DictWriter(output_file, fieldnames=CSV_FIELDS)
        writer.writeheader()
        writer.writerows(existing_rows)

        for batch_csv in batch_csvs:
            with open(batch_csv, 'r', newline='') as input_file:
                reader = csv.DictReader(input_file)
                if reader.fieldnames != CSV_FIELDS:
                    raise ValueError(f"Unexpected columns in batch CSV: {batch_csv}")

                for row in reader:
                    writer.writerow(row)
                    if row['status'] == 'ok':
                        success_count += 1
                    else:
                        failure_count += 1

    return success_count, failure_count


def main():
    parser = argparse.ArgumentParser(description='Run audio data validity checks in parallel batches.')
    parser.add_argument('--manifest-path', type=Path, default=DEFAULT_MANIFEST_PATH)
    parser.add_argument('--output-csv', type=Path, default=DEFAULT_OUTPUT_CSV)
    parser.add_argument('--batch-dir', type=Path, default=DEFAULT_BATCH_DIR)
    parser.add_argument('--file-count', type=int, default=200)
    parser.add_argument('--process-count', type=int, default=8)
    parser.add_argument('--seed', type=int, default=2025)
    parser.add_argument(
        '--all',
        dest='process_all',
        action='store_true',
        help='Check every row in the manifest instead of a random sample.',
    )
    parser.add_argument(
        '--resume',
        action='store_true',
        help='Skip file paths already present in the output CSV and preserve existing rows when merging.',
    )
    parser.add_argument('--audio-backend', choices=['auto', 'soundfile', 'ffmpeg'], default='auto')
    parser.add_argument('--window-seconds', type=float, default=5.0)
    parser.add_argument('--near-silence-threshold', type=float, default=1e-4)
    parser.add_argument('--flatness-threshold', type=float, default=1e-7)
    parser.add_argument('--dc-offset-threshold', type=float, default=0.01)
    parser.add_argument('--overwrite', action='store_true')
    args = parser.parse_args()

    if args.overwrite and args.resume:
        raise ValueError('--overwrite and --resume cannot be used together')
    if not args.process_all and args.file_count < 1:
        raise ValueError('--file-count must be at least 1')
    if args.process_count < 1:
        raise ValueError('--process-count must be at least 1')

    existing_rows = read_output_rows(args.output_csv) if args.resume else []
    output_csv, batch_dir = prepare_output_paths(
        args.output_csv,
        args.batch_dir,
        args.overwrite,
        args.resume,
    )
    rows = read_manifest_rows(args.manifest_path)
    selected_rows = rows if args.process_all else sample_rows(rows, args.file_count, args.seed)
    rows_to_check = remaining_rows(selected_rows, existing_rows) if args.resume else selected_rows
    batches = split_batches(rows_to_check, args.process_count)
    batch_csvs = [
        batch_dir / f'batch_{batch_number:03d}.csv'
        for batch_number in range(1, len(batches) + 1)
    ]

    print(f"Manifest: {args.manifest_path}")
    print(f"Files selected: {len(selected_rows)}")
    if args.process_all:
        print("Selection: all manifest rows")
    else:
        print(f"Selection: random sample, seed {args.seed}")
    if args.resume:
        print(f"Existing output rows: {len(existing_rows)}")
        print(f"Already analyzed file paths: {len(analyzed_file_paths(existing_rows))}")
        print(f"Files remaining: {len(rows_to_check)}")
    print(f"Processes: {len(batches)}")
    print(f"Audio backend: {args.audio_backend}")

    if not rows_to_check:
        success_count, failure_count = merge_batch_csvs([], output_csv, existing_rows=existing_rows)
        print('No files remaining to check.')
        print(f"Merged output CSV: {output_csv}")
        print(f"Batch directory: {batch_dir}")
        print(f"Files checked successfully: {success_count}")
        print(f"Files failed: {failure_count}")
        return

    failed_batches, elapsed_seconds = run_batches(args, batches, batch_dir)
    if failed_batches:
        raise SystemExit('One or more batches failed; not merging output CSVs.')

    success_count, failure_count = merge_batch_csvs(batch_csvs, output_csv, existing_rows=existing_rows)

    print(f"Merged output CSV: {output_csv}")
    print(f"Batch directory: {batch_dir}")
    print(f"Files checked successfully: {success_count}")
    print(f"Files failed: {failure_count}")
    print(f"Elapsed seconds: {elapsed_seconds:.1f}")


if __name__ == "__main__":
    main()