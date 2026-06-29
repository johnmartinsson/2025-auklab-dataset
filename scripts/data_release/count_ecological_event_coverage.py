import argparse
import csv
import json
import sys
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Optional

import pandas as pd
import yaml

REPO_ROOT = next(parent for parent in Path(__file__).resolve().parents if (parent / 'src').is_dir())
if str(REPO_ROOT) not in sys.path:
	sys.path.insert(0, str(REPO_ROOT))

from src.common import media_file_start_time, parse_config_datetime, parse_file_location_id


PUBLIC_EVENT_COLUMNS = [
	'egg_laid_at_utc',
	'egg_hatched_at_utc',
	'chick_jumped_at_utc',
	'egg_lost_at_utc',
	'chick_lost_at_utc',
]
DATABASE_EVENT_COLUMNS = [
	'EggDate',
	'HatchDate',
	'ChickGoneDate',
	'EggLossDate',
	'ChickLossDate',
]
EVENT_COLUMN_ALIASES = dict(zip(DATABASE_EVENT_COLUMNS, PUBLIC_EVENT_COLUMNS))
TEN_MINUTE_DURATION = timedelta(minutes=10)
FULL_HOUR_DURATION = timedelta(hours=1)
DEFAULT_DATA_RELEASE_CONFIG_PATH = REPO_ROOT / 'config' / 'data_release.yaml'


@dataclass(frozen=True)
class StagedSeries:
	key: str
	release_name: str
	extension: str
	media_type: str
	station_scoped: bool


@dataclass(frozen=True)
class FileWindow:
	start_time: pd.Timestamp
	end_time: pd.Timestamp
	station_name: Optional[str]
	file_name: str
	release_path: str


STAGED_SERIES = [
	StagedSeries('main_data_opus', 'main_data', '.opus', 'audio', False),
	StagedSeries('main_data_mkv', 'main_data', '.mkv', 'video', True),
	StagedSeries('complementary_data_wav', 'complementary_data', '.wav', 'audio', False),
]


def latest_staged_files_dir():
	candidates = sorted(
		path
		for path in (REPO_ROOT / 'artefacts' / 'data_release').glob('*/staged_files')
		if path.is_dir()
	)
	if not candidates:
		raise FileNotFoundError('No staged_files directories found under artefacts/data_release')
	return candidates[-1]


def normalize_staged_files_dir(path):
	if path is None:
		return latest_staged_files_dir()

	staged_dir = Path(path)
	if not staged_dir.is_absolute():
		staged_dir = REPO_ROOT / staged_dir
	if (staged_dir / 'staged_files').is_dir():
		staged_dir = staged_dir / 'staged_files'
	return staged_dir


def default_events_csv(staged_dir):
	for release_name in ('main_data', 'complementary_data'):
		candidate = staged_dir / release_name / 'metadata' / 'ecological_events.csv'
		if candidate.exists():
			return candidate
	raise FileNotFoundError(f'No metadata/ecological_events.csv found under {staged_dir}')


def default_event_time_window(config_path):
	with open(config_path, 'r') as f:
		config = yaml.safe_load(f)

	start_times = []
	end_times = []
	for release_config in config.values():
		if not isinstance(release_config, dict):
			continue
		for modality_config in release_config.values():
			if not isinstance(modality_config, dict):
				continue
			if 'start_date' in modality_config:
				start_times.append(parse_config_datetime(modality_config['start_date']))
			if 'end_date' in modality_config:
				end_times.append(parse_config_datetime(modality_config['end_date'], is_end=True))

	if not start_times or not end_times:
		return None, None
	return min(start_times), max(end_times)


def load_identifier_station_map(config_path, top_level_key):
	with open(config_path, 'r') as f:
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


def load_station_names(config_path, top_level_key):
	with open(config_path, 'r') as f:
		config = json.load(f)

	return {
		item['station_name']
		for item in config[top_level_key].values()
		if item.get('station_name')
	}


def load_events(events_csv_path, start_time=None, end_time=None):
	events = pd.read_csv(events_csv_path)
	if 'station_name' not in events.columns:
		raise ValueError(f'{events_csv_path} must contain a station_name column')
	present_public_columns = [column for column in PUBLIC_EVENT_COLUMNS if column in events.columns]
	present_database_columns = [column for column in DATABASE_EVENT_COLUMNS if column in events.columns]
	event_columns = present_public_columns or present_database_columns

	rows = []
	for row_index, row in events.iterrows():
		station_name = row['station_name']
		for source_column in event_columns:
			event_time = pd.to_datetime(row[source_column], errors='coerce')
			if pd.isna(event_time):
				continue
			if start_time is not None and event_time < start_time:
				continue
			if end_time is not None and event_time > end_time:
				continue

			event_column = EVENT_COLUMN_ALIASES.get(source_column, source_column)
			rows.append({
				'event_id': f'{row_index}:{event_column}',
				'pair_id': row.get('pair_id', row.get('PairID', '')),
				'station_name': station_name,
				'event_column': event_column,
				'event_time': event_time,
			})

	return pd.DataFrame(rows, columns=['event_id', 'pair_id', 'station_name', 'event_column', 'event_time'])


def audio_duration(file_name):
	if Path(file_name).stem.startswith('auklab_zoom_f8_pro_'):
		return FULL_HOUR_DURATION
	return TEN_MINUTE_DURATION


def file_duration(series, file_name):
	if series.media_type == 'video':
		return TEN_MINUTE_DURATION
	return audio_duration(file_name)


def rows_from_files_csv(release_root, extension):
	files_csv_path = release_root / 'metadata' / 'files.csv'
	if not files_csv_path.exists():
		return None

	with open(files_csv_path, 'r', newline='') as f:
		rows = [row for row in csv.DictReader(f) if Path(row['file_name']).suffix.lower() == extension]
	return rows


def rows_from_filesystem(release_root, extension, media_type):
	rows = []
	for path in sorted(release_root.rglob(f'*{extension}')):
		if not path.is_file():
			continue

		start_time = media_file_start_time(path, media_type)
		if start_time is None:
			continue

		rows.append({
			'release_path': path.relative_to(release_root).as_posix(),
			'file_name': path.name,
			'start_time': start_time.isoformat(sep=' '),
		})
	return rows


def load_file_windows(staged_dir, series, camera_station_map):
	release_root = staged_dir / series.release_name
	rows = rows_from_files_csv(release_root, series.extension)
	if rows is None:
		rows = rows_from_filesystem(release_root, series.extension, series.media_type)

	file_windows = []
	skipped_without_station = 0
	skipped_without_start_time = 0
	for row in rows:
		file_name = row['file_name']
		start_time = pd.to_datetime(row.get('start_time'), errors='coerce')
		if pd.isna(start_time):
			parsed_start_time = media_file_start_time(file_name, series.media_type)
			if parsed_start_time is None:
				skipped_without_start_time += 1
				continue
			start_time = pd.Timestamp(parsed_start_time)

		station_name = None
		if series.station_scoped:
			station_name = camera_station_map.get(parse_file_location_id(file_name))
			if station_name is None:
				skipped_without_station += 1
				continue

		file_windows.append(FileWindow(
			start_time=start_time,
			end_time=start_time + file_duration(series, file_name),
			station_name=station_name,
			file_name=file_name,
			release_path=row.get('release_path', ''),
		))

	return file_windows, skipped_without_station, skipped_without_start_time


def event_is_covered(event, file_windows, station_scoped):
	for file_window in file_windows:
		if station_scoped and file_window.station_name != event.station_name:
			continue
		if file_window.start_time <= event.event_time < file_window.end_time:
			return True
	return False


def uncovered_events(events, covered_event_ids, eligible_station_names):
	eligible_events = events[events['station_name'].isin(eligible_station_names)]
	return eligible_events[~eligible_events['event_id'].isin(covered_event_ids)].sort_values('event_time')


def matching_file_windows(file_windows, station_scoped, station_name):
	if not station_scoped:
		return file_windows
	return [file_window for file_window in file_windows if file_window.station_name == station_name]


def nearest_file_windows(event, file_windows, station_scoped):
	windows = matching_file_windows(file_windows, station_scoped, event.station_name)
	previous_windows = [file_window for file_window in windows if file_window.end_time <= event.event_time]
	next_windows = [file_window for file_window in windows if file_window.start_time > event.event_time]
	previous_window = max(previous_windows, key=lambda file_window: file_window.end_time, default=None)
	next_window = min(next_windows, key=lambda file_window: file_window.start_time, default=None)
	return previous_window, next_window


def format_window_time(file_window, field_name):
	if file_window is None:
		return ''
	return getattr(file_window, field_name)


def minutes_between(start_time, end_time):
	if start_time is None or end_time is None:
		return ''
	return f'{(end_time - start_time).total_seconds() / 60:.1f}'


def merged_windows(file_windows):
	if not file_windows:
		return []

	merged = []
	for file_window in sorted(file_windows, key=lambda item: (item.start_time, item.end_time)):
		if not merged or file_window.start_time > merged[-1][1]:
			merged.append([file_window.start_time, file_window.end_time])
		else:
			merged[-1][1] = max(merged[-1][1], file_window.end_time)
	return merged


def coverage_gaps(file_windows):
	windows = merged_windows(file_windows)
	return [
		(windows[index][1], windows[index + 1][0])
		for index in range(len(windows) - 1)
		if windows[index][1] < windows[index + 1][0]
	]


def file_window_covered_event_ids(file_window, events, station_scoped):
	covered_event_ids = []
	for event in events.itertuples(index=False):
		if station_scoped and file_window.station_name != event.station_name:
			continue
		if file_window.start_time <= event.event_time < file_window.end_time:
			covered_event_ids.append(event.event_id)
	return covered_event_ids


def summarize_series(events, series, file_windows, eligible_station_names):
	if eligible_station_names is None:
		eligible_events = events
	else:
		eligible_events = events[events['station_name'].isin(eligible_station_names)]

	covered_event_ids = {
		event.event_id
		for event in eligible_events.itertuples(index=False)
		if event_is_covered(event, file_windows, series.station_scoped)
	}

	return {
		'series': series.key,
		'staged_file_count': len(file_windows),
		'eligible_event_count': len(eligible_events),
		'covered_event_count': len(covered_event_ids),
		'uncovered_eligible_event_count': len(eligible_events) - len(covered_event_ids),
		'covered_percent_of_all_events': 100 * len(covered_event_ids) / len(events) if len(events) else 0,
		'covered_percent_of_eligible_events': 100 * len(covered_event_ids) / len(eligible_events) if len(eligible_events) else 0,
		'covered_event_ids': covered_event_ids,
	}


def write_event_details(path, events, summaries):
	detail_rows = []
	for event in events.itertuples(index=False):
		row = event._asdict()
		for summary in summaries:
			row[f"covered_by_{summary['series']}"] = event.event_id in summary['covered_event_ids']
		detail_rows.append(row)

	details = pd.DataFrame(detail_rows)
	details.to_csv(path, index=False)


def write_file_details(path, events, file_windows_by_series, station_names_by_series):
	detail_rows = []
	for series in STAGED_SERIES:
		eligible_station_names = station_names_by_series[series.key]
		eligible_events = events[events['station_name'].isin(eligible_station_names)]
		for file_window in file_windows_by_series[series.key]:
			covered_event_ids = file_window_covered_event_ids(file_window, eligible_events, series.station_scoped)
			detail_rows.append({
				'series': series.key,
				'release_name': series.release_name,
				'file_name': file_window.file_name,
				'release_path': file_window.release_path,
				'station_name': file_window.station_name or '',
				'start_time': file_window.start_time,
				'end_time': file_window.end_time,
				'covered_event_count': len(covered_event_ids),
				'covered_event_ids': ';'.join(covered_event_ids),
			})

	details = pd.DataFrame(detail_rows)
	details.to_csv(path, index=False)


def print_summary(staged_dir, events_csv_path, total_events, summaries, skipped_counts, start_time=None, end_time=None):
	print(f'Staged files dir: {staged_dir}')
	print(f'Ecological events CSV: {events_csv_path}')
	if start_time is not None or end_time is not None:
		print(f'Event time filter: {start_time or "unbounded"} to {end_time or "unbounded"}')
	else:
		print('Event time filter: all events in ecological events CSV')
	print(f'Total ecological breeding events: {total_events}')
	print('')
	print('series,staged_files,eligible_events,covered_events,uncovered_eligible_events,covered_%_of_all_events,covered_%_of_eligible_events')
	for summary in summaries:
		print(
			f"{summary['series']},"
			f"{summary['staged_file_count']},"
			f"{summary['eligible_event_count']},"
			f"{summary['covered_event_count']},"
			f"{summary['uncovered_eligible_event_count']},"
			f"{summary['covered_percent_of_all_events']:.1f},"
			f"{summary['covered_percent_of_eligible_events']:.1f}"
		)

	for series_key, skipped in skipped_counts.items():
		if skipped['without_station'] or skipped['without_start_time']:
			print(
				f"Skipped {series_key}: "
				f"{skipped['without_station']} files without mapped station, "
				f"{skipped['without_start_time']} files without start time"
			)


def print_uncovered_debug(events, summaries, file_windows_by_series, station_names_by_series, debug_series_keys):
	if not debug_series_keys:
		return

	series_by_key = {series.key: series for series in STAGED_SERIES}
	for summary in summaries:
		series_key = summary['series']
		if series_key not in debug_series_keys:
			continue

		series = series_by_key[series_key]
		file_windows = file_windows_by_series[series_key]
		eligible_station_names = station_names_by_series[series_key]
		missing_events = uncovered_events(events, summary['covered_event_ids'], eligible_station_names)
		windows = merged_windows(file_windows)
		gaps = coverage_gaps(file_windows)

		print('')
		print(f'Uncovered eligible events for {series_key}: {len(missing_events)}')
		if windows:
			print(f'{series_key} observed coverage window: {windows[0][0]} to {windows[-1][1]}')
		else:
			print(f'{series_key} observed coverage window: none')
		if gaps:
			largest_gap = max(gaps, key=lambda gap: gap[1] - gap[0])
			largest_gap_minutes = (largest_gap[1] - largest_gap[0]).total_seconds() / 60
			print(f'{series_key} internal coverage gaps: {len(gaps)}; largest {largest_gap[0]} to {largest_gap[1]} ({largest_gap_minutes:.1f} min)')
		else:
			print(f'{series_key} internal coverage gaps: 0')
		if missing_events.empty:
			continue

		print('event_time,station_name,pair_id,event_column,previous_file_end,previous_file_name,minutes_after_previous,next_file_start,next_file_name,minutes_before_next')
		for event in missing_events.itertuples(index=False):
			previous_window, next_window = nearest_file_windows(event, file_windows, series.station_scoped)
			print(
				f'{event.event_time},'
				f'{event.station_name},'
				f'{event.pair_id},'
				f'{event.event_column},'
				f'{format_window_time(previous_window, "end_time")},'
				f'{previous_window.file_name if previous_window else ""},'
				f'{minutes_between(format_window_time(previous_window, "end_time") or None, event.event_time)},'
				f'{format_window_time(next_window, "start_time")},'
				f'{next_window.file_name if next_window else ""},'
				f'{minutes_between(event.event_time, format_window_time(next_window, "start_time") or None)}'
			)


def parse_debug_series(value):
	if not value:
		return set()
	if value == 'all':
		return {series.key for series in STAGED_SERIES}
	debug_series_keys = {item.strip() for item in value.split(',') if item.strip()}
	known_series_keys = {series.key for series in STAGED_SERIES}
	unknown_series_keys = debug_series_keys - known_series_keys
	if unknown_series_keys:
		raise ValueError(f"Unknown debug series: {', '.join(sorted(unknown_series_keys))}")
	return debug_series_keys


def main():
	parser = argparse.ArgumentParser(
		description='Count ecological breeding events covered by staged main_data OPUS, main_data MKV, and complementary_data WAV files.'
	)
	parser.add_argument('staged_files_dir', nargs='?', help='Path to staged_files, or to a data-release output directory containing staged_files. Defaults to the newest artefacts/data_release/*/staged_files directory.')
	parser.add_argument('--events-csv', help='Ecological events CSV to use. Defaults to metadata/ecological_events.csv in the staged release.')
	parser.add_argument('--camera-config', default='config/camera_config.json')
	parser.add_argument('--microphone-config', default='config/microphone_config.json')
	parser.add_argument('--data-release-config', default=str(DEFAULT_DATA_RELEASE_CONFIG_PATH), help='Release date config used for the default event season filter.')
	parser.add_argument('--all-events', action='store_true', help='Count all events in the ecological events CSV instead of filtering to the configured release season.')
	parser.add_argument('--start-date', help='Optional inclusive event start datetime/date.')
	parser.add_argument('--end-date', help='Optional inclusive event end datetime/date.')
	parser.add_argument('--event-details-csv', help='Optional path for one row per event with per-series coverage flags.')
	parser.add_argument('--file-details-csv', help='Optional path for one row per staged OPUS/MKV/WAV file with covered event counts.')
	parser.add_argument('--debug-uncovered-series', help='Print uncovered eligible events for a series key, a comma-separated list of keys, or all.')
	args = parser.parse_args()

	staged_dir = normalize_staged_files_dir(args.staged_files_dir)
	events_csv_path = Path(args.events_csv) if args.events_csv else default_events_csv(staged_dir)
	if not events_csv_path.is_absolute():
		events_csv_path = REPO_ROOT / events_csv_path

	data_release_config_path = Path(args.data_release_config)
	if not data_release_config_path.is_absolute():
		data_release_config_path = REPO_ROOT / data_release_config_path
	default_start_time, default_end_time = (None, None) if args.all_events else default_event_time_window(data_release_config_path)
	start_time = parse_config_datetime(args.start_date) if args.start_date else default_start_time
	end_time = parse_config_datetime(args.end_date, is_end=True) if args.end_date else default_end_time
	events = load_events(events_csv_path, start_time=start_time, end_time=end_time)

	camera_config_path = Path(args.camera_config)
	if not camera_config_path.is_absolute():
		camera_config_path = REPO_ROOT / camera_config_path
	microphone_config_path = Path(args.microphone_config)
	if not microphone_config_path.is_absolute():
		microphone_config_path = REPO_ROOT / microphone_config_path

	camera_station_map = load_identifier_station_map(camera_config_path, 'cameras')
	microphone_station_names = load_station_names(microphone_config_path, 'microphones')
	camera_station_names = set(camera_station_map.values())

	summaries = []
	skipped_counts = {}
	file_windows_by_series = {}
	station_names_by_series = {}
	for series in STAGED_SERIES:
		file_windows, skipped_without_station, skipped_without_start_time = load_file_windows(staged_dir, series, camera_station_map)
		eligible_station_names = camera_station_names if series.station_scoped else microphone_station_names
		file_windows_by_series[series.key] = file_windows
		station_names_by_series[series.key] = eligible_station_names
		summaries.append(summarize_series(events, series, file_windows, eligible_station_names))
		skipped_counts[series.key] = {
			'without_station': skipped_without_station,
			'without_start_time': skipped_without_start_time,
		}

	print_summary(staged_dir, events_csv_path, len(events), summaries, skipped_counts, start_time=start_time, end_time=end_time)
	print_uncovered_debug(
		events,
		summaries,
		file_windows_by_series,
		station_names_by_series,
		parse_debug_series(args.debug_uncovered_series),
	)

	if args.event_details_csv:
		details_path = Path(args.event_details_csv)
		if not details_path.is_absolute():
			details_path = REPO_ROOT / details_path
		details_path.parent.mkdir(parents=True, exist_ok=True)
		write_event_details(details_path, events, summaries)
		print(f'Wrote {details_path}')

	if args.file_details_csv:
		details_path = Path(args.file_details_csv)
		if not details_path.is_absolute():
			details_path = REPO_ROOT / details_path
		details_path.parent.mkdir(parents=True, exist_ok=True)
		write_file_details(details_path, events, file_windows_by_series, station_names_by_series)
		print(f'Wrote {details_path}')


if __name__ == '__main__':
	main()