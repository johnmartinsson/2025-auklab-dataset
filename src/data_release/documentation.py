import csv
import hashlib
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

import yaml

from src.common import REPO_ROOT, artifact_path
from src.data_release.release_scripts import normalized_script_text, release_script_files


MAIN_AUDIO_MANIFEST = artifact_path('release_manifests.main_data_audio_manifest')
MAIN_VIDEO_MANIFEST = artifact_path('release_manifests.main_data_video_manifest')
MAIN_WEATHER_MANIFEST = artifact_path('release_manifests.main_data_weather_manifest')
COMPLEMENTARY_AUDIO_MANIFEST = artifact_path('release_manifests.complementary_data_audio_manifest')
VALID_AUDIO_FILES = artifact_path('file_validity.valid_audio_files')
INVALID_AUDIO_FILES = artifact_path('file_validity.invalid_audio_files')
VALID_COMPRESSED_AUDIO_FILES = artifact_path('file_validity.valid_compressed_audio_files')
VALID_VIDEO_FILES = artifact_path('file_validity.valid_video_files')
INVALID_VIDEO_FILES = artifact_path('file_validity.invalid_video_files')
VALID_WEATHER_FILES = artifact_path('file_validity.valid_weather_files')
INVALID_WEATHER_FILES = artifact_path('file_validity.invalid_weather_files')
AUDIO_DATA_VALIDITY = artifact_path('analysis.audio_data_validity')
EXPORT_SCRIPT_PATH = 'scripts/data_release/export_data.py'

RELEASE_INFO = {
	'main_data': {
		'title': 'AukLab 2025 Main Data',
		'intended_host': 'Swedish SND',
		'description': 'Primary compressed audio, selected video, and weather data.',
		'related_data': 'The complementary_data release on Zenodo contains original WAV audio around selected ecological events.',
	},
	'complementary_data': {
		'title': 'AukLab 2025 Complementary Data',
		'intended_host': 'Zenodo',
		'description': 'Original WAV audio around selected ecological events.',
		'related_data': 'The main_data release on Swedish SND contains the primary compressed audio, selected video, and weather data.',
	},
}

FILES_FIELDS = ['release_path', 'media_type', 'file_name', 'start_time', 'file_size_bytes', 'sha256', 'archive_name']
VALIDATION_FIELDS = ['release_name', 'check_name', 'scope', 'status', 'details']
RELEASE_SHA256SUMS_NAME = 'SHA256SUMS.txt'


def should_report_progress(index, total):
	if total <= 20:
		return True
	if index == 1 or index == total:
		return True
	return index % 100 == 0


def write_csv(path, rows, fieldnames):
	Path(path).parent.mkdir(parents=True, exist_ok=True)
	with open(path, 'w', newline='') as f:
		writer = csv.DictWriter(f, fieldnames=fieldnames)
		writer.writeheader()
		writer.writerows(rows)


def write_text(path, text):
	Path(path).parent.mkdir(parents=True, exist_ok=True)
	Path(path).write_text(text.strip() + '\n', encoding='utf-8')


def repo_relative(path):
	path = Path(path)
	if not path.is_absolute():
		return path.as_posix()

	try:
		return path.relative_to(REPO_ROOT).as_posix()
	except ValueError:
		return path.as_posix()


def sha256_file(path):
	digest = hashlib.sha256()
	with open(path, 'rb') as f:
		for chunk in iter(lambda: f.read(1024 * 1024), b''):
			digest.update(chunk)
	return digest.hexdigest()


def write_release_sha256sums(release_root):
	checksum_path = release_root / 'metadata' / RELEASE_SHA256SUMS_NAME
	legacy_checksum_path = release_root / 'metadata' / 'checksums.csv'
	if legacy_checksum_path.exists():
		legacy_checksum_path.unlink()

	paths = [
		path
		for path in sorted(release_root.rglob('*'))
		if path.is_file() and path != checksum_path
	]
	lines = []
	total = len(paths)
	print(f"{release_root.name}: writing release SHA256SUMS for {total} files", flush=True)
	started_at = time.perf_counter()
	for index, path in enumerate(paths, start=1):
		rel_path = path.relative_to(release_root).as_posix()
		lines.append(f'{sha256_file(path)}  {rel_path}')
		if should_report_progress(index, total):
			elapsed_seconds = time.perf_counter() - started_at
			print(f"{release_root.name}: release SHA256SUMS {index}/{total} files in {elapsed_seconds / 60:.1f} minutes", flush=True)

	checksum_path.write_text('\n'.join(lines) + '\n', encoding='utf-8')


def git_commit():
	try:
		result = subprocess.run(
			['git', 'rev-parse', 'HEAD'],
			cwd=REPO_ROOT,
			check=True,
			capture_output=True,
			text=True,
		)
		return result.stdout.strip()
	except Exception:
		return None


def git_status_porcelain():
	try:
		result = subprocess.run(
			['git', 'status', '--short', '--untracked-files=no'],
			cwd=REPO_ROOT,
			check=True,
			capture_output=True,
			text=True,
		)
		return result.stdout.strip()
	except Exception:
		return None


def count_nonempty_lines(path):
	path = Path(path)
	if not path.exists():
		return None

	with path.open('r') as f:
		return sum(1 for line in f if line.strip())


def csv_status_counts(path, status_column='status'):
	path = Path(path)
	if not path.exists():
		return None

	counts = {}
	with path.open('r', newline='') as f:
		for row in csv.DictReader(f):
			status = row.get(status_column, '') or 'missing'
			counts[status] = counts.get(status, 0) + 1
	return counts


def format_details(details):
	return '; '.join(f'{key}={value}' for key, value in details.items() if value is not None)


def date_ranges(config, release_name):
	ranges = {}
	for media_type, media_config in config.get(release_name, {}).items():
		if not isinstance(media_config, dict):
			continue
		if 'start_date' not in media_config or 'end_date' not in media_config:
			continue
		ranges[media_type] = {
			'start_date': str(media_config['start_date']),
			'end_date': str(media_config['end_date']),
		}
	return ranges


def release_formats(config, release_name):
	if release_name == 'main_data':
		return {
			'audio': config['main_data']['audio']['compression']['extension'],
			'video': '.mkv',
			'weather': '.db',
		}

	return {'audio': '.wav'}


def write_release_readme(release_root, release_name):
	info = RELEASE_INFO[release_name]
	extract_script = f'extract_{release_name}.py'
	text = f"""
# {info['title']}

This directory contains the `{release_name}` portion of the AukLab 2025 data release.

Intended host: {info['intended_host']}.

{info['description']}

## Contents

- `data/`: released data files.
- `metadata/`: file manifests, checksums, provenance, validation summary, ecological events, and copied configuration files.
- `{extract_script}`: verifies and extracts data archives.

## Related Data

{info['related_data']}

## Checksums

Use `metadata/files.csv` for the data-file inventory and `metadata/SHA256SUMS.txt` to verify all files in this release directory.

## Extract And Verify

First extract the metadata archive:

```bash
unzip {release_name}_metadata.zip
```

Then verify and extract the data archives:

```bash
python {release_name}/{extract_script} --archives-dir . --output-dir .
```

The script verifies each data archive before extraction and verifies the files from that archive after extraction. It exits on the first failure by default.

To verify downloaded data archives without extracting them:

```bash
python {release_name}/{extract_script} --archives-dir . --verify-only
```

To continue after failed archives and list failures at the end:

```bash
python {release_name}/{extract_script} --archives-dir . --output-dir . --keep-going
```

To extract one archive at a time, verify its files, and remove each archive after successful verification:

```bash
python {release_name}/{extract_script} --archives-dir . --output-dir . --verify-and-remove-in-place
```

DOI, license, citation, and contact details are placeholders until final publication.
"""
	write_text(release_root / 'README.md', text)


def write_release_scripts(release_root, release_name):
	for file_name, text in release_script_files(release_name).items():
		write_text(release_root / file_name, normalized_script_text(text))


def write_metadata_readme(release_root):
	text = """
# Metadata

This directory contains metadata for the release directory one level above.

## Files

- `README.md`: this file.
- `files.csv`: release-relative data-file inventory with file sizes, SHA-256 checksums, and archive membership.
- `archives.csv`: release-relative list of data archives produced for this release. The extraction script uses this file to verify downloaded archives before extraction.
- `SHA256SUMS.txt`: standard SHA-256 checksum file for all files in the release directory, excluding `metadata/SHA256SUMS.txt` itself. Run from the release root with `sha256sum -c metadata/SHA256SUMS.txt`.
- `provenance.yaml`: short summary of how the release directory was generated.
- `validation_summary.csv`: compact summary of validation checks and counts.
- `ecological_events.csv`: ecological event metadata used for event-based selection.
- `config/`: copied configuration files used during release preparation.

Paths in `files.csv` and `SHA256SUMS.txt` are relative to the release root.

## Ecological Events

`ecological_events.csv` contains 2025 per-station breeding-event metadata exported from the AukLab ecological metadata database. Each row represents a breeding record joined to the station metadata used during release selection. The released file contains only the fields needed to identify stations and event times.

Important fields:

- `pair_id`: breeding-pair identifier from the source database.
- `station_id`: station identifier from the source database.
- `station_name`: station name used to connect ecological events to microphone and camera locations.
- `breeding_year`: breeding year.
- `egg_laid_at_utc`: date or datetime associated with egg laying.
- `egg_hatched_at_utc`: date or datetime associated with hatching.
- `chick_jumped_at_utc`: date or datetime when the chick jumped or was no longer present.
- `egg_lost_at_utc`: date or datetime associated with egg loss, if applicable.
- `chick_lost_at_utc`: date or datetime associated with chick loss, if applicable.

Date fields may be empty when an event was not recorded for a row. The event-date columns above were used to select event-focused video windows and complementary original WAV audio.
"""
	write_text(release_root / 'metadata' / 'README.md', text)


def write_files_manifest(release_root, selected_media):
	rows = []
	total = sum(len(selected_rows) for _, selected_rows in selected_media)
	processed = 0
	print(f"{release_root.name}: writing files.csv for {total} data files", flush=True)
	started_at = time.perf_counter()
	for media_type, selected_rows in selected_media:
		for row in selected_rows:
			processed += 1
			path = release_root / row['release_path']
			rows.append({
				'release_path': row['release_path'],
				'media_type': media_type,
				'file_name': row['file_name'],
				'start_time': row['start_time'],
				'file_size_bytes': path.stat().st_size,
				'sha256': sha256_file(path),
				'archive_name': '',
			})
			if should_report_progress(processed, total):
				elapsed_seconds = time.perf_counter() - started_at
				print(f"{release_root.name}: files.csv hashed {processed}/{total} data files in {elapsed_seconds / 60:.1f} minutes", flush=True)

	write_csv(release_root / 'metadata' / 'files.csv', rows, FILES_FIELDS)
	return rows


def summarize_files(files_rows):
	summary = {}
	for row in files_rows:
		media_type = row['media_type']
		entry = summary.setdefault(media_type, {'file_count': 0, 'file_size_bytes': 0})
		entry['file_count'] += 1
		entry['file_size_bytes'] += int(row['file_size_bytes'])
	return summary


def selected_file_date_ranges(files_rows):
	ranges = {}
	for row in files_rows:
		media_type = row['media_type']
		start_time = row.get('start_time')
		if not start_time:
			continue

		entry = ranges.setdefault(media_type, {'start_time': start_time, 'end_time': start_time})
		entry['start_time'] = min(entry['start_time'], start_time)
		entry['end_time'] = max(entry['end_time'], start_time)
	return ranges


def source_manifests_for_release(release_name):
	if release_name == 'main_data':
		return [
			repo_relative(MAIN_AUDIO_MANIFEST),
			repo_relative(MAIN_VIDEO_MANIFEST),
			repo_relative(MAIN_WEATHER_MANIFEST),
		]

	return [repo_relative(COMPLEMENTARY_AUDIO_MANIFEST)]


def source_manifest_sha256s(release_name):
	checksums = {}
	for manifest_path in source_manifests_for_release(release_name):
		path = REPO_ROOT / manifest_path
		checksums[manifest_path] = sha256_file(path) if path.exists() else None
	return checksums


def write_provenance(release_root, release_name, config, dummy, files_rows):
	info = RELEASE_INFO[release_name]
	git_status = git_status_porcelain()
	data = {
		'release_name': release_name,
		'title': info['title'],
		'intended_host': info['intended_host'],
		'generated_at_utc': datetime.now(timezone.utc).isoformat(timespec='seconds'),
		'dummy_export': bool(dummy),
		'git_commit': git_commit() or 'unknown',
		'git_dirty': bool(git_status),
		'git_status_porcelain': git_status or '',
		'generated_by': EXPORT_SCRIPT_PATH,
		'description': info['description'],
		'related_data': info['related_data'],
		'date_ranges': date_ranges(config, release_name),
		'selected_file_date_ranges': selected_file_date_ranges(files_rows),
		'formats': release_formats(config, release_name),
		'file_summary': summarize_files(files_rows),
		'source_manifests': source_manifests_for_release(release_name),
		'source_manifest_sha256s': source_manifest_sha256s(release_name),
	}

	with (release_root / 'metadata' / 'provenance.yaml').open('w') as f:
		yaml.safe_dump(data, f, sort_keys=False)


def validation_row(release_name, check_name, scope, status, details):
	return {
		'release_name': release_name,
		'check_name': check_name,
		'scope': scope,
		'status': status,
		'details': format_details(details),
	}


def file_list_validation_row(release_name, check_name, scope, valid_path, invalid_path):
	valid_count = count_nonempty_lines(valid_path)
	invalid_count = count_nonempty_lines(invalid_path)
	status = 'completed' if valid_count is not None and invalid_count is not None else 'not_available'
	return validation_row(
		release_name,
		check_name,
		scope,
		status,
		{
			'valid_files': valid_count,
			'invalid_files': invalid_count,
			'valid_file_list': repo_relative(valid_path),
			'invalid_file_list': repo_relative(invalid_path),
		},
	)


def write_validation_summary(release_root, release_name, selected_audio, selected_video, selected_weather):
	rows = [
		validation_row(
			release_name,
			'release_selection',
			'all selected release files',
			'completed',
			{
				'audio_files': len(selected_audio),
				'video_files': len(selected_video),
				'weather_files': len(selected_weather),
			},
		),
		file_list_validation_row(
			release_name,
			'source_audio_file_validity',
			'audio source files',
			VALID_AUDIO_FILES,
			INVALID_AUDIO_FILES,
		),
	]

	if release_name == 'main_data':
		compressed_count = count_nonempty_lines(VALID_COMPRESSED_AUDIO_FILES)
		rows.append(validation_row(
			release_name,
			'compressed_audio_file_list',
			'compressed main-data audio files',
			'completed' if compressed_count is not None else 'not_available',
			{
				'valid_compressed_audio_files': compressed_count,
				'file_list': repo_relative(VALID_COMPRESSED_AUDIO_FILES),
			},
		))
		rows.extend([
			file_list_validation_row(
				release_name,
				'source_video_file_validity',
				'video source files',
				VALID_VIDEO_FILES,
				INVALID_VIDEO_FILES,
			),
			file_list_validation_row(
				release_name,
				'source_weather_file_validity',
				'weather source files',
				VALID_WEATHER_FILES,
				INVALID_WEATHER_FILES,
			),
		])

		status_counts = csv_status_counts(AUDIO_DATA_VALIDITY)
		rows.append(validation_row(
			release_name,
			'main_audio_data_validity',
			'selected main-data audio files',
			'completed' if status_counts is not None else 'not_available',
			{
				'csv': repo_relative(AUDIO_DATA_VALIDITY),
				**(status_counts or {}),
			},
		))

	write_csv(release_root / 'metadata' / 'validation_summary.csv', rows, VALIDATION_FIELDS)


def write_release_documentation(release_root, release_name, selected_audio, selected_video, selected_weather, config, dummy):
	write_release_readme(release_root, release_name)
	write_release_scripts(release_root, release_name)
	write_metadata_readme(release_root)
	files_rows = write_files_manifest(
		release_root,
		[
			('audio', selected_audio),
			('video', selected_video),
			('weather', selected_weather),
		],
	)
	write_provenance(release_root, release_name, config, dummy, files_rows)
	write_validation_summary(release_root, release_name, selected_audio, selected_video, selected_weather)