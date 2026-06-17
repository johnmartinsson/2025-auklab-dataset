import csv
import json
import os
import re
from datetime import date, datetime, time, timedelta
from pathlib import Path

import yaml


EVENT_DATE_COLUMNS = [
	'EggDate',
	'HatchDate',
	'ChickGoneDate',
	'EggLossDate',
	'ChickLossDate',
]

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ARTIFACT_PATHS_CONFIG_PATH = REPO_ROOT / 'config/artifact_paths.yaml'


def parse_config_datetime(value, is_end=False):
	if isinstance(value, datetime):
		return value
	if isinstance(value, date):
		return datetime.combine(value, time.max if is_end else time.min)

	value = str(value)
	if len(value) == 10:
		return datetime.combine(datetime.strptime(value, '%Y-%m-%d').date(), time.max if is_end else time.min)
	return datetime.fromisoformat(value)


def parse_file_start_time(file_path):
	file_name = os.path.basename(file_path)

	match = re.search(r'(\d{8}T\d{6})', file_name)
	if match:
		return datetime.strptime(match.group(1), '%Y%m%dT%H%M%S')

	match = re.search(r'(\d{8})_(\d{6})', file_name)
	if match:
		return datetime.strptime(''.join(match.groups()), '%Y%m%d%H%M%S')

	return None


def parse_weather_file_start_time(file_path):
	date_text = os.path.basename(file_path).split('_', 1)[0]
	try:
		return datetime.strptime(date_text, '%Y%m%d')
	except ValueError:
		return None


def media_file_start_time(file_path, media_type, round_start=True):
	if media_type in {'audio', 'video'}:
		start_time = parse_file_start_time(file_path)
		if start_time is not None and round_start:
			start_time = round_to_nearest_minute(start_time)
		return start_time
	if media_type == 'weather':
		return parse_weather_file_start_time(file_path)
	raise ValueError(f'Unknown media type: {media_type}')


def file_in_time_window(file_path, media_type, start_time=None, end_time=None, round_start=True):
	file_start_time = media_file_start_time(file_path, media_type, round_start=round_start)
	if file_start_time is None:
		return False
	if start_time is not None and file_start_time < start_time:
		return False
	if end_time is not None and file_start_time > end_time:
		return False
	return True


def filter_files_by_time_window(file_paths, media_type, start_time=None, end_time=None, round_start=True):
	included = []
	skipped_without_timestamp = []
	skipped_outside_window = []
	for file_path in file_paths:
		file_start_time = media_file_start_time(file_path, media_type, round_start=round_start)
		if file_start_time is None:
			skipped_without_timestamp.append(file_path)
			continue
		if start_time is not None and file_start_time < start_time:
			skipped_outside_window.append(file_path)
			continue
		if end_time is not None and file_start_time > end_time:
			skipped_outside_window.append(file_path)
			continue
		included.append(file_path)
	return included, skipped_without_timestamp, skipped_outside_window


def load_line_list(path):
	with open(path, 'r') as f:
		return [line.strip() for line in f if line.strip()]


def load_artifact_paths(config_path=DEFAULT_ARTIFACT_PATHS_CONFIG_PATH, repo_root=None):
	config_path = Path(config_path)
	if repo_root is None:
		repo_root = REPO_ROOT
	else:
		repo_root = Path(repo_root)

	with open(config_path, 'r') as f:
		config = yaml.safe_load(f)

	paths = {}
	for category_name, artifacts in config.get('artifacts', {}).items():
		for artifact_name, artifact_config in artifacts.items():
			artifact_path = Path(artifact_config['path'])
			if not artifact_path.is_absolute():
				artifact_path = repo_root / artifact_path
			paths[f'{category_name}.{artifact_name}'] = artifact_path

	return paths


def artifact_path(key, config_path=DEFAULT_ARTIFACT_PATHS_CONFIG_PATH, repo_root=None):
	return load_artifact_paths(config_path, repo_root)[key]


def load_station_names(path, top_level_key):
	with open(path, 'r') as f:
		config = json.load(f)

	return {
		item['station_name']
		for item in config[top_level_key].values()
		if item.get('station_name')
	}


def load_identifier_station_map(path, top_level_key):
	with open(path, 'r') as f:
		config = json.load(f)

	identifier_station_map = {}
	for identifier, item in config[top_level_key].items():
		station_name = item.get('station_name')
		if not station_name:
			continue

		identifier_station_map[identifier] = station_name
		for alias in item.get('aliases', []):
			identifier_station_map[alias] = station_name

	return identifier_station_map


def get_event_times_by_station(station_events, station_names, start_date, end_date):
	station_events = station_events[station_events['station_name'].isin(station_names)]
	event_times_by_station = {station_name: [] for station_name in station_names}

	for _, row in station_events.iterrows():
		station_name = row['station_name']
		for event_name in EVENT_DATE_COLUMNS:
			if event_name not in station_events.columns:
				continue

			event_time = row[event_name]
			if event_time is None or event_time != event_time:
				continue

			event_time = event_time.to_pydatetime()
			if start_date <= event_time <= end_date:
				event_times_by_station[station_name].append(event_time)

	return {
		station_name: sorted(event_times)
		for station_name, event_times in event_times_by_station.items()
	}


def flatten_event_times(event_times_by_station):
	return sorted(
		event_time
		for event_times in event_times_by_station.values()
		for event_time in event_times
	)


def file_contains_event(file_start_time, event_times, file_duration):
	file_end_time = file_start_time + file_duration
	return any(file_start_time <= event_time < file_end_time for event_time in event_times)


def round_to_nearest_minute(start_time):
	if start_time.second >= 30:
		start_time += timedelta(minutes=1)

	return start_time.replace(second=0, microsecond=0)


def parse_file_location_id(file_path):
	return os.path.basename(file_path).split('_', 1)[0]


def make_file_manifest_row(file_path, start_time):
	return {
		'file_path': file_path,
		'file_name': os.path.basename(file_path),
		'start_time': start_time.isoformat(sep=' '),
		'file_size_bytes': os.path.getsize(file_path),
	}


def sum_file_size_bytes(manifest_rows):
	return sum(row['file_size_bytes'] for row in manifest_rows)


def bytes_to_gb(size_bytes):
	return size_bytes / 1_000_000_000


def write_manifest(path, manifest_rows):
	Path(path).parent.mkdir(parents=True, exist_ok=True)
	with open(path, 'w', newline='') as f:
		fieldnames = ['file_path', 'file_name', 'start_time', 'file_size_bytes']
		writer = csv.DictWriter(f, fieldnames=fieldnames)
		writer.writeheader()
		writer.writerows(manifest_rows)