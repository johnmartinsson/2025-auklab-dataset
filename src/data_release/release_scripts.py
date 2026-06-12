from textwrap import dedent


VERIFY_DOWNLOAD = r'''
#!/usr/bin/env python3
import argparse
import csv
import hashlib
import sys
from pathlib import Path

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


def default_manifest_path(release_root, archives_dir):
    top_level_manifest = archives_dir / 'archives.csv'
    if top_level_manifest.exists():
        return top_level_manifest
    return release_root / 'metadata' / 'archives.csv'


def load_archive_rows(release_root, archives_dir, manifest_path):
    manifest_path = manifest_path or default_manifest_path(release_root, archives_dir)
    rows = [row for row in read_csv(manifest_path) if row.get('release_name') == RELEASE_NAME]
    return manifest_path, rows


def verify_archive(archives_dir, row):
    archive_name = row['archive_name']
    archive_path = archives_dir / archive_name
    errors = []

    if not archive_path.exists():
        return archive_name, [f'missing archive: {archive_path}']

    expected_size = int(row['archive_size_bytes'])
    actual_size = archive_path.stat().st_size
    if actual_size != expected_size:
        errors.append(f'size mismatch: expected {expected_size}, got {actual_size}')

    expected_sha256 = row.get('sha256', '')
    if expected_sha256:
        actual_sha256 = sha256_file(archive_path)
        if actual_sha256 != expected_sha256:
            errors.append(f'sha256 mismatch: expected {expected_sha256}, got {actual_sha256}')

    return archive_name, errors


def main():
    parser = argparse.ArgumentParser(description='Verify downloaded release archives.')
    parser.add_argument('--archives-dir', type=Path, default=None, help='Directory containing the downloaded zip archives. Defaults to the parent of this release directory.')
    parser.add_argument('--archive-manifest', type=Path, default=None, help='Optional archives.csv path. Defaults to archives-dir/archives.csv, then metadata/archives.csv.')
    args = parser.parse_args()

    release_root = Path(__file__).resolve().parent
    archives_dir = args.archives_dir.resolve() if args.archives_dir else release_root.parent
    manifest_path, rows = load_archive_rows(release_root, archives_dir, args.archive_manifest)

    if not rows:
        print(f'No archive rows found for {RELEASE_NAME} in {manifest_path}', file=sys.stderr)
        return 1

    failure_count = 0
    for row in rows:
        archive_name, errors = verify_archive(archives_dir, row)
        if errors:
            failure_count += 1
            print(f'FAILED {archive_name}')
            for error in errors:
                print(f'  {error}')
        else:
            print(f'OK {archive_name}')

    if failure_count:
        print(f'Archives failed: {failure_count}', file=sys.stderr)
        return 1

    print(f'All archives verified for {RELEASE_NAME}.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
'''


VERIFY_EXTRACTION = r'''
#!/usr/bin/env python3
import argparse
import csv
import hashlib
import sys
from pathlib import Path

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


def verify_rows(release_root, rows):
    failure_count = 0
    for row in rows:
        release_path = row['release_path']
        file_path = release_root / release_path
        errors = []

        if not file_path.exists():
            errors.append(f'missing file: {file_path}')
        else:
            expected_size = int(row['file_size_bytes'])
            actual_size = file_path.stat().st_size
            if actual_size != expected_size:
                errors.append(f'size mismatch: expected {expected_size}, got {actual_size}')

            expected_sha256 = row.get('sha256', '')
            if expected_sha256:
                actual_sha256 = sha256_file(file_path)
                if actual_sha256 != expected_sha256:
                    errors.append(f'sha256 mismatch: expected {expected_sha256}, got {actual_sha256}')

        if errors:
            failure_count += 1
            print(f'FAILED {release_path}')
            for error in errors:
                print(f'  {error}')

    return failure_count


def main():
    parser = argparse.ArgumentParser(description='Verify extracted release data files.')
    parser.add_argument('--release-root', type=Path, default=None, help='Extracted release root. Defaults to the directory containing this script.')
    parser.add_argument('--archive-name', help='Verify only files assigned to one archive.')
    args = parser.parse_args()

    release_root = args.release_root.resolve() if args.release_root else Path(__file__).resolve().parent
    files_path = release_root / 'metadata' / 'files.csv'
    rows = read_csv(files_path)
    if args.archive_name:
        rows = [row for row in rows if row.get('archive_name') == args.archive_name]

    if not rows:
        print(f'No files to verify for {RELEASE_NAME}.', file=sys.stderr)
        return 1

    failure_count = verify_rows(release_root, rows)
    if failure_count:
        print(f'Files failed: {failure_count}', file=sys.stderr)
        return 1

    print(f'All extracted files verified for {RELEASE_NAME}.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
'''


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


def main():
    parser = argparse.ArgumentParser(description=f'Extract {RELEASE_NAME} data archives.')
    parser.add_argument('--archives-dir', type=Path, default=None, help='Directory containing downloaded data part archives. Defaults to the parent of this release directory.')
    parser.add_argument('--output-dir', type=Path, default=None, help='Directory to extract into. Defaults to the parent of this release directory.')
    parser.add_argument('--verify-and-remove-in-place', action='store_true', help='Verify each archive, extract it, verify its files, then delete that archive.')
    args = parser.parse_args()

    script_release_root = Path(__file__).resolve().parent
    archives_dir = args.archives_dir.resolve() if args.archives_dir else script_release_root.parent
    output_dir = args.output_dir.resolve() if args.output_dir else script_release_root.parent
    release_root = output_dir / RELEASE_NAME

    archive_rows = read_csv(script_release_root / 'metadata' / 'archives.csv')
    archive_rows = [row for row in archive_rows if row.get('archive_type') == 'data']
    file_rows = read_csv(script_release_root / 'metadata' / 'files.csv')

    for row in archive_rows:
        archive_name = row['archive_name']
        archive_path = archives_dir / archive_name
        if not archive_path.exists():
            print(f'Missing archive: {archive_path}', file=sys.stderr)
            return 1

        if args.verify_and_remove_in_place:
            archive_errors = verify_archive(archive_path, row)
            if archive_errors:
                print(f'FAILED {archive_name}', file=sys.stderr)
                for error in archive_errors:
                    print(f'  {error}', file=sys.stderr)
                return 1

        print(f'Extracting {archive_name}')
        safe_extract(archive_path, output_dir)

        if args.verify_and_remove_in_place:
            rows_for_archive = [file_row for file_row in file_rows if file_row.get('archive_name') == archive_name]
            extraction_errors = verify_extracted_rows(release_root, rows_for_archive)
            if extraction_errors:
                print(f'FAILED extracted files from {archive_name}', file=sys.stderr)
                for error in extraction_errors[:20]:
                    print(f'  {error}', file=sys.stderr)
                if len(extraction_errors) > 20:
                    print(f'  ... {len(extraction_errors) - 20} more errors', file=sys.stderr)
                return 1

            archive_path.unlink()
            print(f'Verified and removed {archive_name}')

    print(f'Finished extracting {RELEASE_NAME}.')
    if not args.verify_and_remove_in_place:
        print('Run verify_extraction.py to verify extracted data files.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
'''


def release_script_files(release_name):
    extract_name = f"extract_{release_name}.py"
    return {
        'verify_download.py': VERIFY_DOWNLOAD.replace('__RELEASE_NAME__', release_name),
        'verify_extraction.py': VERIFY_EXTRACTION.replace('__RELEASE_NAME__', release_name),
        extract_name: EXTRACT.replace('__RELEASE_NAME__', release_name),
    }


def normalized_script_text(text):
    return dedent(text).strip() + '\n'
