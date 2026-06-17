import argparse
import csv
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path

import yaml

REPO_ROOT = next(parent for parent in Path(__file__).resolve().parents if (parent / 'src').is_dir())
if str(REPO_ROOT) not in sys.path:
	sys.path.insert(0, str(REPO_ROOT))

from src.common import artifact_path
from src.data_release.documentation import write_csv, write_release_documentation, write_release_sha256sums
from src.data_loading.auklab_db import load_station_events


MAIN_AUDIO_MANIFEST = artifact_path('release_manifests.main_data_audio_manifest')
MAIN_VIDEO_MANIFEST = artifact_path('release_manifests.main_data_video_manifest')
MAIN_WEATHER_MANIFEST = artifact_path('release_manifests.main_data_weather_manifest')
COMPLEMENTARY_AUDIO_MANIFEST = artifact_path('release_manifests.complementary_data_audio_manifest')
SELECTED_FILE_ARTIFACT_DIR = artifact_path('release_provenence.output_dir')
DATA_RELEASE_CONFIG_PATH = 'config/data_release.yaml'
MAIN_CONFIG_PATH = 'config/config.yaml'
CONFIG_DIR = 'config'
MAIN_AUDIO_COMPRESSION_RATIO = 0.04

SELECTED_FIELDS = [
	'release_path',
	'source_file_path',
	'file_name',
	'start_time',
	'original_file_size_bytes',
	'estimated_release_size_bytes',
]

PUBLIC_ECOLOGICAL_EVENT_FIELDS = [
	('PairID', 'pair_id'),
	('station_id', 'station_id'),
	('station_name', 'station_name'),
	('Yr', 'breeding_year'),
	('EggDate', 'egg_laid_at_utc'),
	('HatchDate', 'egg_hatched_at_utc'),
	('ChickGoneDate', 'chick_jumped_at_utc'),
	('EggLossDate', 'egg_lost_at_utc'),
	('ChickLossDate', 'chick_lost_at_utc'),
]


def should_report_progress(index, total):
	if total <= 20:
		return True
	if index == 1 or index == total:
		return True
	return index % 100 == 0


def read_manifest(path):
	with open(path, 'r', newline='') as f:
		return list(csv.DictReader(f))


def release_file_name(source_file_name, extension):
	return Path(source_file_name).stem + extension


def manifest_has_extension(rows, extension):
	return all(Path(row['file_name']).suffix == extension for row in rows)


def release_path(modality, start_time, file_name, root_dir='data'):
	parts = []
	if root_dir:
		parts.append(root_dir)
	parts.extend([modality, start_time.strftime('%Y-%m-%d'), file_name])
	return Path(*parts)


def create_dummy_file(path):
	path.parent.mkdir(parents=True, exist_ok=True)
	path.write_bytes(b'')


def copy_release_file(source_path, output_path):
	if not source_path.exists():
		raise FileNotFoundError(source_path)
	output_path.parent.mkdir(parents=True, exist_ok=True)
	shutil.copy2(source_path, output_path)


def stage_manifest_rows(release_root, rows, modality, extension, size_multiplier, dummy=True, source_path_func=None, root_dir='data', progress_label=None):
	selected_rows = []
	total = len(rows)
	if progress_label:
		print(f"{progress_label}: staging {total} files", flush=True)
	started_at = time.perf_counter()
	for index, row in enumerate(rows, start=1):
		start_time = datetime.fromisoformat(row['start_time'])
		file_name = release_file_name(row['file_name'], extension)
		rel_path = release_path(modality, start_time, file_name, root_dir=root_dir)
		output_path = release_root / rel_path
		if dummy:
			create_dummy_file(output_path)
		else:
			source_path = source_path_func(row) if source_path_func else Path(row['file_path'])
			copy_release_file(source_path, output_path)

		original_size = int(row['file_size_bytes'])
		selected_rows.append({
			'release_path': rel_path.as_posix(),
			'source_file_path': row['file_path'],
			'file_name': file_name,
			'start_time': row['start_time'],
			'original_file_size_bytes': original_size,
			'estimated_release_size_bytes': int(original_size * size_multiplier),
		})
		if progress_label and should_report_progress(index, total):
			elapsed_seconds = time.perf_counter() - started_at
			print(f"{progress_label}: staged {index}/{total} files in {elapsed_seconds / 60:.1f} minutes", flush=True)

	return selected_rows


def copy_config_files(release_root):
	config_output_dir = release_root / 'metadata' / 'config'
	config_output_dir.mkdir(parents=True, exist_ok=True)
	for path in sorted(Path(CONFIG_DIR).iterdir()):
		if path.is_file():
			shutil.copy2(path, config_output_dir / path.name)


def public_ecological_events(events):
	rename_map = {
		source: public
		for source, public in PUBLIC_ECOLOGICAL_EVENT_FIELDS
		if source in events.columns
	}
	public_columns = [public for _, public in PUBLIC_ECOLOGICAL_EVENT_FIELDS]
	return events.rename(columns=rename_map).reindex(columns=public_columns)


def write_ecological_events(release_root, db_path):
	events = load_station_events(db_path, year=2025)
	public_ecological_events(events).to_csv(release_root / 'metadata' / 'ecological_events.csv', index=False)


def write_selected_file_artifacts(release_name, selected_audio, selected_video, selected_weather):
	output_dir = SELECTED_FILE_ARTIFACT_DIR / release_name
	if output_dir.exists():
		shutil.rmtree(output_dir)
	output_dir.mkdir(parents=True, exist_ok=True)
	write_csv(output_dir / 'selected_audio_files.csv', selected_audio, SELECTED_FIELDS)
	write_csv(output_dir / 'selected_video_files.csv', selected_video, SELECTED_FIELDS)
	write_csv(output_dir / 'selected_weather_files.csv', selected_weather, SELECTED_FIELDS)


def prepare_release_root(output_dir, release_name):
	release_root = Path(output_dir) / release_name
	if release_root.exists():
		shutil.rmtree(release_root)
	(release_root / 'metadata').mkdir(parents=True, exist_ok=True)
	return release_root


def write_metadata(release_root, release_name, selected_audio, selected_video, selected_weather, db_path, config, dummy):
	write_selected_file_artifacts(release_name, selected_audio, selected_video, selected_weather)
	write_ecological_events(release_root, db_path)
	copy_config_files(release_root)
	write_release_documentation(
		release_root,
		release_name,
		selected_audio,
		selected_video,
		selected_weather,
		config,
		dummy,
	)
	write_release_sha256sums(release_root)


def compressed_audio_path(compressed_audio_dir, extension, row):
	return Path(compressed_audio_dir) / release_file_name(row['file_name'], extension)


def export_main_data(output_dir, config, main_config, dummy=True, compressed_audio_dir=None):
	release_root = prepare_release_root(output_dir, 'main_data')
	audio_extension = config['main_data']['audio']['compression']['extension']
	audio_manifest_rows = read_manifest(MAIN_AUDIO_MANIFEST)
	audio_is_compressed = manifest_has_extension(audio_manifest_rows, audio_extension)
	audio_size_multiplier = 1.0 if audio_is_compressed else MAIN_AUDIO_COMPRESSION_RATIO
	if not dummy and not audio_is_compressed and not compressed_audio_dir:
		raise ValueError('Real export with original audio manifest requires --compressed-audio-dir')

	selected_audio = stage_manifest_rows(
		release_root,
		audio_manifest_rows,
		'audio',
		audio_extension,
		audio_size_multiplier,
		dummy=dummy,
		source_path_func=None if audio_is_compressed else lambda row: compressed_audio_path(compressed_audio_dir, audio_extension, row),
		progress_label='main_data audio',
	)
	selected_video = stage_manifest_rows(
		release_root,
		read_manifest(MAIN_VIDEO_MANIFEST),
		'video',
		'.mkv',
		1.0,
		dummy=dummy,
		progress_label='main_data video',
	)
	selected_weather = stage_manifest_rows(
		release_root,
		read_manifest(MAIN_WEATHER_MANIFEST),
		'weather',
		'.db',
		1.0,
		dummy=dummy,
		progress_label='main_data weather',
	)
	write_metadata(
		release_root,
		'main_data',
		selected_audio,
		selected_video,
		selected_weather,
		main_config['ecological_metadata']['file_path'],
		config,
		dummy,
	)
	return release_root, len(selected_audio), len(selected_video), len(selected_weather)


def export_complementary_data(output_dir, config, main_config, dummy=True):
	release_root = prepare_release_root(output_dir, 'complementary_data')
	selected_audio = stage_manifest_rows(
		release_root,
		read_manifest(COMPLEMENTARY_AUDIO_MANIFEST),
		'audio',
		'.wav',
		1.0,
		dummy=dummy,
		progress_label='complementary_data audio',
	)
	write_metadata(
		release_root,
		'complementary_data',
		selected_audio,
		[],
		[],
		main_config['ecological_metadata']['file_path'],
		config,
		dummy,
	)
	return release_root, len(selected_audio), 0


def main():
	parser = argparse.ArgumentParser(description='Export staged data release directories.')
	parser.add_argument('output_dir')
	parser.add_argument('--real', action='store_true', help='Copy real data files instead of creating empty placeholders.')
	parser.add_argument('--compressed-audio-dir', help='Directory with compressed main_data audio files when the audio manifest points to original WAV files.')
	args = parser.parse_args()

	with open(DATA_RELEASE_CONFIG_PATH, 'r') as f:
		config = yaml.safe_load(f)
	with open(MAIN_CONFIG_PATH, 'r') as f:
		main_config = yaml.safe_load(f)

	dummy = not args.real
	main_root, main_audio_count, main_video_count, main_weather_count = export_main_data(args.output_dir, config, main_config, dummy, args.compressed_audio_dir)
	complementary_root, complementary_audio_count, _ = export_complementary_data(args.output_dir, config, main_config, dummy)

	print(f"Exported {main_root}")
	print(f"Main data audio files: {main_audio_count}")
	print(f"Main data video files: {main_video_count}")
	print(f"Main data weather files: {main_weather_count}")
	print(f"Exported {complementary_root}")
	print(f"Complementary data audio files: {complementary_audio_count}")
	if dummy:
		print("Dummy data files are empty placeholders")


if __name__ == "__main__":
	main()