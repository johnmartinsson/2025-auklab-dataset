import csv
import time
from pathlib import Path
from zipfile import ZIP_STORED, ZipFile

from src.common import artifact_path
from src.data_release.documentation import FILES_FIELDS, sha256_file, write_csv


RELEASE_NAMES = ['main_data', 'complementary_data']
MAIN_AUDIO_COMPRESSION_RATIO = 0.04
MAIN_AUDIO_MANIFEST = artifact_path('release_manifests.main_data_audio_manifest')
ARCHIVE_FIELDS = [
	'archive_name',
	'release_name',
	'archive_type',
	'part_number',
	'archive_size_bytes',
	'sha256',
	'file_count',
	'data_file_count',
	'data_size_bytes',
]

RELEASE_MANIFESTS = {
	'main_data': [
		(artifact_path('release_manifests.main_data_audio_manifest'), 'audio', '.opus', MAIN_AUDIO_COMPRESSION_RATIO, 'data'),
		(artifact_path('release_manifests.main_data_video_manifest'), 'video', '.mkv', 1.0, 'data'),
		(artifact_path('release_manifests.main_data_weather_manifest'), 'weather', '.db', 1.0, 'data'),
	],
	'complementary_data': [
		(artifact_path('release_manifests.complementary_data_audio_manifest'), 'audio', '.wav', 1.0, 'data'),
	],
}


def should_report_progress(index, total):
	if total <= 20:
		return True
	if index == 1 or index == total:
		return True
	return index % 100 == 0


def release_path(row, modality, extension, root_dir):
	date_dir = row['start_time'][:10]
	file_name = Path(row['file_name']).stem + extension
	parts = []
	if root_dir:
		parts.append(root_dir)
	parts.extend([modality, date_dir, file_name])
	return '/'.join(parts)


def read_manifest_sizes(release_name):
	estimated_sizes = {}
	for manifest_name, modality, extension, multiplier, root_dir in RELEASE_MANIFESTS[release_name]:
		manifest_path = Path(manifest_name)
		with open(manifest_path, 'r', newline='') as f:
			for row in csv.DictReader(f):
				row_multiplier = multiplier
				if manifest_name == MAIN_AUDIO_MANIFEST and Path(row['file_name']).suffix == extension:
					row_multiplier = 1.0

				size_bytes = int(int(row['file_size_bytes']) * row_multiplier)
				estimated_sizes[release_path(row, modality, extension, root_dir)] = size_bytes

	return estimated_sizes


def release_files(release_root, subdir):
	root = release_root / subdir
	if not root.exists():
		return []
	return sorted(path for path in root.rglob('*') if path.is_file())


def metadata_payload_files(release_root):
	return sorted(
		path
		for path in release_root.rglob('*')
		if path.is_file() and path.relative_to(release_root).parts[0] != 'data'
	)


def split_into_chunks(files, release_root, estimated_sizes, target_size_bytes):
	chunks = []
	current_chunk = []
	current_size = 0
	missing_size_count = 0
	total_size = 0

	for path in files:
		rel_path = path.relative_to(release_root).as_posix()
		if rel_path in estimated_sizes:
			estimated_size = estimated_sizes[rel_path]
		else:
			estimated_size = path.stat().st_size
			missing_size_count += 1

		if current_chunk and current_size + estimated_size > target_size_bytes:
			chunks.append(current_chunk)
			current_chunk = []
			current_size = 0

		current_chunk.append(path)
		current_size += estimated_size
		total_size += estimated_size

	if current_chunk:
		chunks.append(current_chunk)

	return chunks, total_size, missing_size_count


def write_archive(archive_path, release_name, release_root, files):
	total = len(files)
	print(f"{archive_path.name}: writing {total} files", flush=True)
	started_at = time.perf_counter()
	with ZipFile(archive_path, 'w', compression=ZIP_STORED, allowZip64=True) as archive:
		for index, path in enumerate(files, start=1):
			rel_path = path.relative_to(release_root).as_posix()
			archive.write(path, f"{release_name}/{rel_path}")
			if should_report_progress(index, total):
				elapsed_seconds = time.perf_counter() - started_at
				print(f"{archive_path.name}: wrote {index}/{total} files in {elapsed_seconds / 60:.1f} minutes", flush=True)
	print(f"{archive_path.name}: finished writing {archive_path.stat().st_size / 1_000_000_000:.2f} GB", flush=True)


def archive_record(archive_path, release_name, archive_type, part_number, files, release_root):
	data_files = [path for path in files if path.relative_to(release_root).parts[0] == 'data']
	print(f"{archive_path.name}: calculating SHA-256", flush=True)
	started_at = time.perf_counter()
	archive_sha256 = sha256_file(archive_path)
	elapsed_seconds = time.perf_counter() - started_at
	print(f"{archive_path.name}: SHA-256 finished in {elapsed_seconds / 60:.1f} minutes", flush=True)
	return {
		'archive_name': archive_path.name,
		'release_name': release_name,
		'archive_type': archive_type,
		'part_number': part_number,
		'archive_size_bytes': archive_path.stat().st_size,
		'sha256': archive_sha256,
		'file_count': len(files),
		'data_file_count': len(data_files),
		'data_size_bytes': sum(path.stat().st_size for path in data_files),
	}


def read_files_manifest(release_root):
	path = release_root / 'metadata' / 'files.csv'
	with path.open('r', newline='') as f:
		return list(csv.DictReader(f))


def write_files_manifest(release_root, rows):
	write_csv(release_root / 'metadata' / 'files.csv', rows, FILES_FIELDS)


def update_files_archive_names(release_root, archive_assignments):
	rows = read_files_manifest(release_root)
	missing_paths = []
	for row in rows:
		archive_name = archive_assignments.get(row['release_path'])
		if archive_name is None:
			missing_paths.append(row['release_path'])
			continue
		row['archive_name'] = archive_name

	if missing_paths:
		preview = ', '.join(missing_paths[:5])
		raise ValueError(f"No archive assignment for {len(missing_paths)} files in {release_root / 'metadata' / 'files.csv'}: {preview}")

	write_files_manifest(release_root, rows)


def write_release_checksums(release_root):
	checksum_path = release_root / 'metadata' / 'checksums.csv'
	paths = [
		path
		for path in sorted(release_root.rglob('*'))
		if path.is_file() and path != checksum_path
	]
	rows = []
	total = len(paths)
	print(f"{release_root.name}: refreshing release checksums for {total} files", flush=True)
	started_at = time.perf_counter()
	for index, path in enumerate(paths, start=1):

		rows.append({
			'release_path': path.relative_to(release_root).as_posix(),
			'file_size_bytes': path.stat().st_size,
			'sha256': sha256_file(path),
		})
		if should_report_progress(index, total):
			elapsed_seconds = time.perf_counter() - started_at
			print(f"{release_root.name}: release checksums {index}/{total} files in {elapsed_seconds / 60:.1f} minutes", flush=True)

	write_csv(checksum_path, rows, ['release_path', 'file_size_bytes', 'sha256'])


def remove_old_archives(output_dir, release_name):
	for old_archive in output_dir.glob(f"{release_name}_part_*.zip"):
		old_archive.unlink()
	metadata_archive = output_dir / f"{release_name}_metadata.zip"
	if metadata_archive.exists():
		metadata_archive.unlink()


def package_release(staged_root, output_dir, release_name, target_size_bytes):
	release_root = staged_root / release_name
	if not release_root.exists():
		return [], 0, 0

	output_dir.mkdir(parents=True, exist_ok=True)
	remove_old_archives(output_dir, release_name)

	print(f"{release_name}: reading estimated manifest sizes", flush=True)
	estimated_sizes = read_manifest_sizes(release_name)
	print(f"{release_name}: collecting staged data files", flush=True)
	data_files = release_files(release_root, 'data')
	print(f"{release_name}: found {len(data_files)} staged data files", flush=True)
	chunks, total_size, missing_size_count = split_into_chunks(data_files, release_root, estimated_sizes, target_size_bytes)
	print(f"{release_name}: split into {len(chunks)} data archives", flush=True)

	archive_records = []
	archive_assignments = {}
	for index, chunk in enumerate(chunks, start=1):
		archive_path = output_dir / f"{release_name}_part_{index:03d}.zip"
		print(f"{release_name}: packaging data archive {index}/{len(chunks)}", flush=True)
		write_archive(archive_path, release_name, release_root, chunk)
		archive_records.append(archive_record(archive_path, release_name, 'data', index, chunk, release_root))
		for path in chunk:
			archive_assignments[path.relative_to(release_root).as_posix()] = archive_path.name

	update_files_archive_names(release_root, archive_assignments)
	write_csv(release_root / 'metadata' / 'archives.csv', archive_records, ARCHIVE_FIELDS)
	write_release_checksums(release_root)

	metadata_files = metadata_payload_files(release_root)
	metadata_archive_path = output_dir / f"{release_name}_metadata.zip"
	print(f"{release_name}: packaging metadata archive with {len(metadata_files)} files", flush=True)
	write_archive(metadata_archive_path, release_name, release_root, metadata_files)
	metadata_record = archive_record(metadata_archive_path, release_name, 'metadata', '', metadata_files, release_root)

	return [metadata_record] + archive_records, total_size, missing_size_count


def write_output_archive_manifest(output_dir, archive_records):
	write_csv(output_dir / 'archives.csv', archive_records, ARCHIVE_FIELDS)


def write_sha256sums(output_dir, archive_records):
	lines = [
		f"{row['sha256']}  {row['archive_name']}"
		for row in archive_records
	]
	(output_dir / 'SHA256SUMS.txt').write_text('\n'.join(lines) + '\n')


def write_archive_readme(output_dir, archive_records):
	release_names = sorted({row['release_name'] for row in archive_records})
	metadata_archives = [row['archive_name'] for row in archive_records if row['archive_type'] == 'metadata']
	release_lines = '\n'.join(f"- `{release_name}`" for release_name in release_names)
	metadata_lines = '\n'.join(f"- `{archive_name}`" for archive_name in metadata_archives)
	text = f"""
# AukLab 2025 Data Release Archives

This directory contains zip archives for the AukLab 2025 data release.

The archive files are kept in one flat directory. Each zip file extracts into its own release directory, such as `main_data/` or `complementary_data/`, so the archives do not overwrite each other.

Included releases:

{release_lines}

## Files

- `README.md`: this file.
- `archives.csv`: archive sizes, SHA-256 checksums, and release membership.
- `SHA256SUMS.txt`: SHA-256 checksums for all zip archives.
- `*_metadata.zip`: README files, metadata, and the extraction helper script for each release.
- `*_part_*.zip`: data archives.

## Start Here

First extract the metadata archive for the release you want to use:

```bash
unzip main_data_metadata.zip
```

or:

```bash
unzip complementary_data_metadata.zip
```

Metadata archives in this directory:

{metadata_lines}

Then follow the README inside the extracted release directory. The extraction script verifies each data archive before extraction and verifies the files from that archive after extraction.

For example:

```bash
python main_data/extract_main_data.py --archives-dir . --output-dir .
```

To verify downloaded data archives without extracting them:

```bash
python main_data/extract_main_data.py --archives-dir . --verify-only
```

To extract one archive at a time, verify it, and remove each data archive after successful verification:

```bash
python main_data/extract_main_data.py --archives-dir . --output-dir . --verify-and-remove-in-place
```
"""
	(output_dir / 'README.md').write_text(text.strip() + '\n', encoding='utf-8')


def package_releases(staged_root, output_dir, target_size_bytes, release_names=RELEASE_NAMES):
	output_dir.mkdir(parents=True, exist_ok=True)
	for output_metadata in [output_dir / 'README.md', output_dir / 'archives.csv', output_dir / 'SHA256SUMS.txt']:
		if output_metadata.exists():
			output_metadata.unlink()

	results = []
	all_archive_records = []
	for release_name in release_names:
		archive_records, total_size, missing_size_count = package_release(
			staged_root,
			output_dir,
			release_name,
			target_size_bytes,
		)
		all_archive_records.extend(archive_records)
		results.append({
			'release_name': release_name,
			'archive_records': archive_records,
			'total_size': total_size,
			'missing_size_count': missing_size_count,
		})

	write_output_archive_manifest(output_dir, all_archive_records)
	write_sha256sums(output_dir, all_archive_records)
	write_archive_readme(output_dir, all_archive_records)
	return results
