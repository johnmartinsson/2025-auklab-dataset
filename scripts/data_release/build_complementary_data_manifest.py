import argparse
import sys
from datetime import timedelta
from pathlib import Path

import yaml

REPO_ROOT = next(parent for parent in Path(__file__).resolve().parents if (parent / 'src').is_dir())
if str(REPO_ROOT) not in sys.path:
	sys.path.insert(0, str(REPO_ROOT))

from src.common import artifact_path, bytes_to_gb, file_contains_event, flatten_event_times, get_event_times_by_station, load_line_list, load_station_names, make_file_manifest_row, media_file_start_time, parse_config_datetime, sum_file_size_bytes, write_manifest
from src.data_loading.auklab_db import load_station_events


VALID_AUDIO_FILES_PATH = artifact_path('file_validity.valid_audio_files')
AUDIO_MANIFEST_PATH = artifact_path('release_manifests.complementary_data_audio_manifest')
DATA_RELEASE_CONFIG_PATH = 'config/data_release.yaml'
MAIN_CONFIG_PATH = 'config/config.yaml'
MICROPHONE_CONFIG_PATH = 'config/microphone_config.json'
AUDIO_FILE_DURATION = timedelta(minutes=10)

def get_audio_date_range(config):
	date_config = config['complementary_data']['audio']
	return (
		parse_config_datetime(date_config['start_date']),
		parse_config_datetime(date_config['end_date'], is_end=True),
	)

def load_ecological_event_times(db_path, station_names, start_date, end_date):
	station_events = load_station_events(db_path)
	return flatten_event_times(get_event_times_by_station(station_events, station_names, start_date, end_date))


def build_audio_manifest(release_config, db_path):
	start_date, end_date = get_audio_date_range(release_config)
	station_names = load_station_names(MICROPHONE_CONFIG_PATH, 'microphones')
	event_times = load_ecological_event_times(db_path, station_names, start_date, end_date)
	manifest_rows = []

	for file_path in load_line_list(VALID_AUDIO_FILES_PATH):
		start_time = media_file_start_time(file_path, 'audio')
		if start_time is None or start_time < start_date or start_time > end_date:
			continue
		if not file_contains_event(start_time, event_times, AUDIO_FILE_DURATION):
			continue

		manifest_rows.append(make_file_manifest_row(file_path, start_time))

	write_manifest(AUDIO_MANIFEST_PATH, manifest_rows)

	return len(manifest_rows), sum_file_size_bytes(manifest_rows), len(event_times)


def main():
	parser = argparse.ArgumentParser(description='Build complementary data audio manifest.')
	parser.add_argument('--start-date')
	parser.add_argument('--end-date')
	args = parser.parse_args()

	with open(DATA_RELEASE_CONFIG_PATH, 'r') as f:
		release_config = yaml.safe_load(f)
	with open(MAIN_CONFIG_PATH, 'r') as f:
		main_config = yaml.safe_load(f)
	if args.start_date:
		release_config['complementary_data']['audio']['start_date'] = args.start_date
	if args.end_date:
		release_config['complementary_data']['audio']['end_date'] = args.end_date

	file_count, total_size_bytes, event_count = build_audio_manifest(
		release_config,
		main_config['ecological_metadata']['file_path'],
	)

	print(f"Microphone ecological event times: {event_count}")
	print(f"Complementary audio manifest files: {file_count}")
	print(f"Total complementary audio size GB: {bytes_to_gb(total_size_bytes):.2f}")
	print(f"Wrote {AUDIO_MANIFEST_PATH}")


if __name__ == "__main__":
	main()
