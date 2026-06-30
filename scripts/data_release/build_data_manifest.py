import argparse
import random
import sys
from datetime import timedelta
from pathlib import Path

import yaml

REPO_ROOT = next(parent for parent in Path(__file__).resolve().parents if (parent / 'src').is_dir())
if str(REPO_ROOT) not in sys.path:
	sys.path.insert(0, str(REPO_ROOT))

from src.common import artifact_path, bytes_to_gb, file_contains_event, flatten_event_times, get_event_times_by_station, load_identifier_station_map, load_line_list, load_station_names, make_file_manifest_row, media_file_start_time, parse_config_datetime, parse_file_location_id, sum_file_size_bytes, write_manifest
from src.data_loading.auklab_db import load_station_events


VALID_AUDIO_FILES_PATH = artifact_path('file_validity.valid_audio_files')
VALID_COMPRESSED_AUDIO_FILES_PATH = artifact_path('file_validity.valid_compressed_audio_files')
VALID_VIDEO_FILES_PATH = artifact_path('file_validity.valid_video_files')
VALID_WEATHER_FILES_PATH = artifact_path('file_validity.valid_weather_files')
COMPRESSED_AUDIO_MANIFEST_PATH = artifact_path('release_manifests.compressed_audio_manifest')
UNCOMPRESSED_AUDIO_MANIFEST_PATH = artifact_path('release_manifests.uncompressed_audio_manifest')
VIDEO_MANIFEST_PATH = artifact_path('release_manifests.video_manifest')
WEATHER_MANIFEST_PATH = artifact_path('release_manifests.weather_manifest')
DATA_RELEASE_CONFIG_PATH = 'config/data_release.yaml'
MAIN_CONFIG_PATH = 'config/config.yaml'
CAMERA_CONFIG_PATH = 'config/camera_config.json'
MICROPHONE_CONFIG_PATH = 'config/microphone_config.json'
COMPRESSION_RATIO = 0.04
RANDOM_SEED = 2025
AUDIO_FILE_DURATION = timedelta(minutes=10)
VIDEO_FILE_DURATION = timedelta(minutes=10)


def get_date_range(config, media_type):
	date_config = config[media_type]
	return (
		parse_config_datetime(date_config['start_date']),
		parse_config_datetime(date_config['end_date'], is_end=True),
	)


def build_compressed_audio_manifest(config, compressed_audio=False):
	start_date, end_date = get_date_range(config, 'compressed_audio')
	audio_files_path = VALID_COMPRESSED_AUDIO_FILES_PATH if compressed_audio else VALID_AUDIO_FILES_PATH
	manifest_rows = []

	for file_path in load_line_list(audio_files_path):
		start_time = media_file_start_time(file_path, 'audio')
		if start_time is None or start_time < start_date or start_time > end_date:
			continue

		manifest_rows.append(make_file_manifest_row(file_path, start_time))

	write_manifest(COMPRESSED_AUDIO_MANIFEST_PATH, manifest_rows)

	total_size_bytes = sum_file_size_bytes(manifest_rows)
	estimated_release_size_bytes = total_size_bytes if compressed_audio else total_size_bytes * COMPRESSION_RATIO
	return len(manifest_rows), total_size_bytes, estimated_release_size_bytes


def load_ecological_event_times(db_path, station_names, start_date, end_date):
	station_events = load_station_events(db_path)
	return flatten_event_times(get_event_times_by_station(station_events, station_names, start_date, end_date))


def build_uncompressed_audio_manifest(config, db_path):
	start_date, end_date = get_date_range(config, 'uncompressed_audio')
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

	write_manifest(UNCOMPRESSED_AUDIO_MANIFEST_PATH, manifest_rows)

	return len(manifest_rows), sum_file_size_bytes(manifest_rows), len(event_times)


def build_weather_manifest(config):
	start_date, end_date = get_date_range(config, 'weather')
	manifest_rows = []

	for file_path in load_line_list(VALID_WEATHER_FILES_PATH):
		start_time = media_file_start_time(file_path, 'weather')
		if start_time is None or start_time < start_date or start_time > end_date:
			continue

		manifest_rows.append(make_file_manifest_row(file_path, start_time))

	write_manifest(WEATHER_MANIFEST_PATH, manifest_rows)

	total_size_bytes = sum_file_size_bytes(manifest_rows)
	return len(manifest_rows), total_size_bytes


def build_video_manifest(release_config, db_path, reserved_size_bytes):
	start_date, end_date = get_date_range(release_config, 'video')
	identifier_station_map = load_identifier_station_map(CAMERA_CONFIG_PATH, 'cameras')
	station_events = load_station_events(db_path)
	event_times_by_station = get_event_times_by_station(
		station_events,
		set(identifier_station_map.values()),
		start_date,
		end_date,
	)
	video_files_by_start_time = {}
	event_window_start_times = set()

	for file_path in load_line_list(VALID_VIDEO_FILES_PATH):
		start_time = media_file_start_time(file_path, 'video')
		if start_time is None or start_time < start_date or start_time > end_date:
			continue

		station_name = identifier_station_map.get(parse_file_location_id(file_path))
		if not station_name:
			continue

		video_files_by_start_time.setdefault(start_time, []).append(file_path)
		if file_contains_event(start_time, event_times_by_station.get(station_name, []), VIDEO_FILE_DURATION):
			event_window_start_times.add(start_time)

	selected_start_times = set(event_window_start_times)
	event_manifest_rows = [
		make_file_manifest_row(file_path, start_time)
		for start_time in sorted(event_window_start_times)
		for file_path in video_files_by_start_time.get(start_time, [])
	]
	event_video_size_bytes = sum_file_size_bytes(event_manifest_rows)
	remaining_budget_bytes = release_config['target_size_gb'] * 1_000_000_000 - reserved_size_bytes - event_video_size_bytes

	remaining_start_times = sorted(set(video_files_by_start_time) - event_window_start_times)
	random.Random(RANDOM_SEED).shuffle(remaining_start_times)

	for start_time in remaining_start_times:
		if remaining_budget_bytes <= 0:
			break

		window_rows = [
			make_file_manifest_row(file_path, start_time)
			for file_path in video_files_by_start_time[start_time]
		]
		window_size_bytes = sum_file_size_bytes(window_rows)
		if window_size_bytes > remaining_budget_bytes:
			continue

		selected_start_times.add(start_time)
		remaining_budget_bytes -= window_size_bytes

	manifest_rows = [
		make_file_manifest_row(file_path, start_time)
		for start_time in sorted(selected_start_times)
		for file_path in video_files_by_start_time[start_time]
	]

	write_manifest(VIDEO_MANIFEST_PATH, manifest_rows)
	return (
		len(manifest_rows),
		sum_file_size_bytes(manifest_rows),
		sum(len(times) for times in event_times_by_station.values()),
		len(event_manifest_rows),
		len(manifest_rows) - len(event_manifest_rows),
	)


def apply_date_overrides(release_config, start_date, end_date):
	for media_type in ('compressed_audio', 'uncompressed_audio', 'video', 'weather'):
		if start_date:
			release_config[media_type]['start_date'] = start_date
		if end_date:
			release_config[media_type]['end_date'] = end_date


def main():
	parser = argparse.ArgumentParser(description='Build SND data release manifests.')
	parser.add_argument('--start-date')
	parser.add_argument('--end-date')
	parser.add_argument('--compressed-audio', action='store_true', help=f'Build the compressed audio manifest from {VALID_COMPRESSED_AUDIO_FILES_PATH}.')
	args = parser.parse_args()

	with open(DATA_RELEASE_CONFIG_PATH, 'r') as f:
		release_config = yaml.safe_load(f)
	with open(MAIN_CONFIG_PATH, 'r') as f:
		main_config = yaml.safe_load(f)
	apply_date_overrides(release_config, args.start_date, args.end_date)

	compressed_file_count, compressed_total_size_bytes, estimated_compressed_size_bytes = build_compressed_audio_manifest(release_config, args.compressed_audio)
	uncompressed_file_count, uncompressed_total_size_bytes, microphone_event_count = build_uncompressed_audio_manifest(
		release_config,
		main_config['ecological_metadata']['file_path'],
	)
	weather_file_count, weather_total_size_bytes = build_weather_manifest(release_config)
	reserved_size_bytes = estimated_compressed_size_bytes + uncompressed_total_size_bytes + weather_total_size_bytes
	video_file_count, video_total_size_bytes, video_event_count, event_video_file_count, random_video_file_count = build_video_manifest(
		release_config,
		main_config['ecological_metadata']['file_path'],
		reserved_size_bytes,
	)
	target_size_bytes = release_config['target_size_gb'] * 1_000_000_000
	estimated_release_size_bytes = reserved_size_bytes + video_total_size_bytes
	remaining_budget_bytes = target_size_bytes - estimated_release_size_bytes

	print(f"Compressed audio manifest files: {compressed_file_count}")
	print(f"Compressed audio manifest source: {'compressed' if args.compressed_audio else 'original'}")
	print(f"Total compressed audio source size GB: {bytes_to_gb(compressed_total_size_bytes):.2f}")
	print(f"Estimated compressed audio release size GB: {bytes_to_gb(estimated_compressed_size_bytes):.2f}")
	print(f"Wrote {COMPRESSED_AUDIO_MANIFEST_PATH}")
	print(f"Microphone ecological event times: {microphone_event_count}")
	print(f"Uncompressed audio manifest files: {uncompressed_file_count}")
	print(f"Total uncompressed audio size GB: {bytes_to_gb(uncompressed_total_size_bytes):.2f}")
	print(f"Wrote {UNCOMPRESSED_AUDIO_MANIFEST_PATH}")
	print(f"Camera ecological event times: {video_event_count}")
	print(f"Event video files: {event_video_file_count}")
	print(f"Random video files: {random_video_file_count}")
	print(f"Video manifest files: {video_file_count}")
	print(f"Total video size GB: {bytes_to_gb(video_total_size_bytes):.2f}")
	print(f"Wrote {VIDEO_MANIFEST_PATH}")
	print(f"Weather manifest files: {weather_file_count}")
	print(f"Total weather size GB: {bytes_to_gb(weather_total_size_bytes):.2f}")
	print(f"Wrote {WEATHER_MANIFEST_PATH}")
	print(f"Target release size GB: {bytes_to_gb(target_size_bytes):.2f}")
	print(f"Estimated release size GB: {bytes_to_gb(estimated_release_size_bytes):.2f}")
	print(f"Remaining release budget GB: {bytes_to_gb(remaining_budget_bytes):.2f}")


if __name__ == "__main__":
	main()