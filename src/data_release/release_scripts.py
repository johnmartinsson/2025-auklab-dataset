from textwrap import dedent


EXTRACT = r'''
#!/usr/bin/env python3
import argparse
import csv
import hashlib
import os
import sys
from pathlib import Path
from zipfile import ZipFile

RELEASE_NAME = "__RELEASE_NAME__"


def sha256_file(path):
    digest = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def read_csv(path):
    with path.open('r', newline='') as f:
        return list(csv.DictReader(f))


def verify_archive(archive_path, row):
    errors = []
    if not archive_path.exists():
        return [f'missing archive: {archive_path}']

    expected_size = int(row['archive_size_bytes'])
    actual_size = archive_path.stat().st_size
    if actual_size != expected_size:
        errors.append(f'size mismatch: expected {expected_size}, got {actual_size}')

    expected_sha256 = row.get('sha256', '')
    if expected_sha256:
        actual_sha256 = sha256_file(archive_path)
        if actual_sha256 != expected_sha256:
            errors.append(f'sha256 mismatch: expected {expected_sha256}, got {actual_sha256}')

    return errors


def verify_extracted_rows(release_root, rows):
    errors = []
    if not rows:
        return ['no files listed in metadata/files.csv for this archive']

    for row in rows:
        release_path = row['release_path']
        file_path = release_root / release_path
        if not file_path.exists():
            errors.append(f'{release_path}: missing file')
            continue

        expected_size = int(row['file_size_bytes'])
        actual_size = file_path.stat().st_size
        if actual_size != expected_size:
            errors.append(f'{release_path}: size mismatch, expected {expected_size}, got {actual_size}')
            continue

        expected_sha256 = row.get('sha256', '')
        if expected_sha256:
            actual_sha256 = sha256_file(file_path)
            if actual_sha256 != expected_sha256:
                errors.append(f'{release_path}: sha256 mismatch')

    return errors


def safe_extract(archive_path, output_dir):
    output_dir = output_dir.resolve()
    with ZipFile(archive_path) as archive:
        for member in archive.infolist():
            target_path = (output_dir / member.filename).resolve()
            if target_path != output_dir and not str(target_path).startswith(str(output_dir) + os.sep):
                raise RuntimeError(f'Unsafe archive path: {member.filename}')
        archive.extractall(output_dir)


def report_errors(archive_name, errors):
    print(f'FAILED {archive_name}', file=sys.stderr)
    for error in errors[:20]:
        print(f'  {error}', file=sys.stderr)
    if len(errors) > 20:
        print(f'  ... {len(errors) - 20} more errors', file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(description=f'Verify and extract {RELEASE_NAME} data archives.')
    parser.add_argument('--archives-dir', type=Path, default=None, help='Directory containing downloaded data part archives. Defaults to the parent of this release directory.')
    parser.add_argument('--output-dir', type=Path, default=None, help='Directory to extract into. Defaults to the parent of this release directory.')
    parser.add_argument('--verify-only', action='store_true', help='Verify downloaded data archives without extracting them.')
    parser.add_argument('--keep-going', action='store_true', help='Continue with later archives after a failed archive or extraction check, then report all failures at the end.')
    parser.add_argument('--verify-and-remove-in-place', action='store_true', help='After each archive is verified, extracted, and its files are verified, delete that archive.')
    args = parser.parse_args()

    if args.verify_only and args.verify_and_remove_in_place:
        print('--verify-only cannot be combined with --verify-and-remove-in-place', file=sys.stderr)
        return 1

    script_release_root = Path(__file__).resolve().parent
    archives_dir = args.archives_dir.resolve() if args.archives_dir else script_release_root.parent
    output_dir = args.output_dir.resolve() if args.output_dir else script_release_root.parent
    release_root = output_dir / RELEASE_NAME

    archive_rows = read_csv(script_release_root / 'metadata' / 'archives.csv')
    archive_rows = [row for row in archive_rows if row.get('archive_type') == 'data']
    file_rows = read_csv(script_release_root / 'metadata' / 'files.csv')

    if not archive_rows:
        print(f'No data archives listed for {RELEASE_NAME}.', file=sys.stderr)
        return 1

    failed_archives = []
    verified_archives = 0
    extracted_archives = 0
    verified_files = 0
    removed_archives = 0

    for row in archive_rows:
        archive_name = row['archive_name']
        archive_path = archives_dir / archive_name

        archive_errors = verify_archive(archive_path, row)
        if archive_errors:
            report_errors(archive_name, archive_errors)
            failed_archives.append(archive_name)
            if not args.keep_going:
                break
            continue

        verified_archives += 1
        print(f'Verified archive {archive_name}')
        if args.verify_only:
            continue

        print(f'Extracting {archive_name}')
        try:
            safe_extract(archive_path, output_dir)
        except Exception as error:
            report_errors(archive_name, [f'extraction failed: {error}'])
            failed_archives.append(archive_name)
            if not args.keep_going:
                break
            continue

        extracted_archives += 1
        rows_for_archive = [file_row for file_row in file_rows if file_row.get('archive_name') == archive_name]
        extraction_errors = verify_extracted_rows(release_root, rows_for_archive)
        if extraction_errors:
            report_errors(archive_name, extraction_errors)
            failed_archives.append(archive_name)
            if not args.keep_going:
                break
            continue

        verified_files += len(rows_for_archive)
        print(f'Verified extracted files from {archive_name}')

        if args.verify_and_remove_in_place:
            archive_path.unlink()
            removed_archives += 1
            print(f'Removed {archive_name}')

    print(f'Archives verified: {verified_archives}')
    if not args.verify_only:
        print(f'Archives extracted: {extracted_archives}')
        print(f'Files verified: {verified_files}')
    if args.verify_and_remove_in_place:
        print(f'Archives removed: {removed_archives}')

    if failed_archives:
        print('Failed archives:', file=sys.stderr)
        for archive_name in failed_archives:
            print(f'  {archive_name}', file=sys.stderr)
        return 1

    if args.verify_only:
        print(f'All data archives verified for {RELEASE_NAME}.')
    else:
        print(f'Finished verifying and extracting {RELEASE_NAME}.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
'''


def release_script_files(release_name):
    extract_name = f"extract_{release_name}.py"
    return {
        extract_name: EXTRACT.replace('__RELEASE_NAME__', release_name),
    }


def normalized_script_text(text):
    return dedent(text).strip() + '\n'
