import argparse
from collections import Counter
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
import tqdm

import yaml

REPO_ROOT = next(parent for parent in Path(__file__).resolve().parents if (parent / 'src').is_dir())
if str(REPO_ROOT) not in sys.path:
	sys.path.insert(0, str(REPO_ROOT))

from src.common import artifact_path, media_file_start_time, parse_config_datetime


DEBUG_MAX_FILE_PASSES = None  # set to None to scan all directories
DEBUG_SUMMARY_PATH = 'debug_video_file_validity.txt'
VALID_VIDEO_FILES_PATH = artifact_path('file_validity.valid_video_files')
INVALID_VIDEO_FILES_PATH = artifact_path('file_validity.invalid_video_files')


def parse_frame_rate(frame_rate):
	if not frame_rate or frame_rate == '0/0':
		return None
	if '/' in frame_rate:
		numerator, denominator = frame_rate.split('/', 1)
		denominator = float(denominator)
		if denominator == 0:
			return None
		return float(numerator) / denominator
	return float(frame_rate)


def get_video_metadata(file_path):
	if shutil.which('ffprobe') is None:
		return None, 'ffprobe not found'

	command = [
		'ffprobe',
		'-v', 'error',
		'-select_streams', 'v:0',
		'-show_entries', 'stream=codec_name,width,height,r_frame_rate,duration:format=duration',
		'-of', 'json',
		file_path,
	]

	try:
		result = subprocess.run(command, capture_output=True, text=True, timeout=10, check=False)
	except subprocess.TimeoutExpired:
		return None, 'ffprobe timed out'

	if result.returncode != 0:
		error = result.stderr.strip() or 'ffprobe failed'
		return None, error

	try:
		metadata = json.loads(result.stdout)
	except json.JSONDecodeError as exc:
		return None, f'could not parse ffprobe output: {exc}'

	streams = metadata.get('streams', [])
	if not streams:
		return None, 'no video stream found'

	return {
		'stream': streams[0],
		'format': metadata.get('format', {}),
	}, None


def check_video_file_properties(file_path, config):
	metadata, error = get_video_metadata(file_path)
	if error:
		return False, f'error reading video file: {error}'

	stream = metadata['stream']
	format_info = metadata['format']
	expected_width, expected_height = config['resolution']
	actual_fps = parse_frame_rate(stream.get('r_frame_rate'))
	duration = stream.get('duration') or format_info.get('duration')

	if stream.get('codec_name') != config['codec']:
		return False, f"invalid codec: expected {config['codec']}, got {stream.get('codec_name')}"
	if stream.get('width') != expected_width or stream.get('height') != expected_height:
		return False, f"invalid resolution: expected {expected_width}x{expected_height}, got {stream.get('width')}x{stream.get('height')}"
	if actual_fps is None or abs(actual_fps - config['fps']) > 0.01:
		return False, f"invalid fps: expected {config['fps']}, got {actual_fps}"

	try:
		duration = float(duration)
	except (TypeError, ValueError):
		return False, 'invalid duration: could not read duration'

	duration_difference = abs(duration - config['file_duration_seconds'])
	if duration_difference > config['file_duration_tolerance_seconds']:
		return False, (
			f"invalid duration: expected {config['file_duration_seconds']} +/- "
			f"{config['file_duration_tolerance_seconds']} seconds, got {duration:.3f} seconds, "
			f"difference {duration_difference:.3f} seconds"
		)

	return True, None


def check_video_file_validity(file_path, config):
	reasons = []

	if not os.path.exists(file_path):
		reasons.append('file does not exist')
	elif os.path.getsize(file_path) == 0:
		reasons.append('file is empty')

	expected_extension = config['expected_extension'].lower()
	if not file_path.lower().endswith(expected_extension):
		reasons.append(f"invalid extension: expected {expected_extension}")

	if not reasons:
		valid_properties, properties_reason = check_video_file_properties(file_path, config)
		if not valid_properties:
			reasons.append(properties_reason)

	return {
		'valid': len(reasons) == 0,
		'reasons': reasons,
	}


def write_results(valid_files, invalid_files):
	VALID_VIDEO_FILES_PATH.parent.mkdir(parents=True, exist_ok=True)
	with open(VALID_VIDEO_FILES_PATH, 'w') as f:
		for file_path in valid_files:
			f.write(file_path + '\n')

	INVALID_VIDEO_FILES_PATH.parent.mkdir(parents=True, exist_ok=True)
	with open(INVALID_VIDEO_FILES_PATH, 'w') as f:
		for file_path, reasons in invalid_files:
			f.write(file_path + ' | ' + '; '.join(reasons) + '\n')


def write_debug_summary(debug_summaries):
	with open(DEBUG_SUMMARY_PATH, 'w') as f:
		for summary in debug_summaries:
			f.write(f"{summary['root']}: {summary['valid']} valid out of {summary['total']} files\n")
			for reason, count in summary['reasons'].most_common():
				f.write(f"  {count} | {reason}\n")
			f.write('\n')


def summarize_reason(reason):
	return reason.split(':', 1)[0]


def parse_date_window(args):
	start_time = parse_config_datetime(args.start_date) if args.start_date else None
	end_time = parse_config_datetime(args.end_date, is_end=True) if args.end_date else None
	return start_time, end_time


def date_filter_enabled(start_time, end_time):
	return start_time is not None or end_time is not None


def should_check_video_file(file_path, start_time, end_time):
	if not date_filter_enabled(start_time, end_time):
		return True, None

	file_start_time = media_file_start_time(file_path, 'video')
	if file_start_time is None:
		return False, 'no timestamp'
	if start_time is not None and file_start_time < start_time:
		return False, 'outside date window'
	if end_time is not None and file_start_time > end_time:
		return False, 'outside date window'
	return True, None


def main():
	parser = argparse.ArgumentParser(description='Check video file validity.')
	parser.add_argument('--start-date', help='Only validate files whose rounded start time is on or after this date/time.')
	parser.add_argument('--end-date', help='Only validate files whose rounded start time is on or before this date/time.')
	args = parser.parse_args()
	start_time, end_time = parse_date_window(args)

	with open('config/config.yaml', 'r') as f:
		config = yaml.safe_load(f)
		video_config = config['video']
		video_root = video_config['video_root']

	print(f"Video root directory: {video_root}")
	if date_filter_enabled(start_time, end_time):
		print(f"Date window: {start_time} to {end_time}")

	valid_files = []
	invalid_files = []
	debug_summaries = []
	file_passes = 0
	skipped_without_timestamp = 0
	skipped_outside_window = 0

	for root, dirs, files in os.walk(video_root):
		if not files:
			continue

		file_passes += 1
		valid_in_directory = 0
		checked_in_directory = 0
		invalid_reasons_in_directory = Counter()
		for file in tqdm.tqdm(files, desc=f"Processing files in {root}"):
			file_path = os.path.join(root, file)
			should_check, skip_reason = should_check_video_file(file_path, start_time, end_time)
			if not should_check:
				if skip_reason == 'no timestamp':
					skipped_without_timestamp += 1
				else:
					skipped_outside_window += 1
				continue

			checked_in_directory += 1
			result = check_video_file_validity(file_path, video_config)
			if result['valid']:
				valid_files.append(file_path)
				valid_in_directory += 1
			else:
				invalid_files.append((file_path, result['reasons']))
				invalid_reasons_in_directory.update(summarize_reason(reason) for reason in result['reasons'])

		debug_summaries.append({
			'root': root,
			'total': checked_in_directory,
			'valid': valid_in_directory,
			'reasons': invalid_reasons_in_directory,
		})
		print(f"{root}: {valid_in_directory} valid out of {checked_in_directory} checked files")

		if DEBUG_MAX_FILE_PASSES is not None and file_passes >= DEBUG_MAX_FILE_PASSES:
			print(f"Debug mode: stopping after {DEBUG_MAX_FILE_PASSES} file passes")
			break

	write_results(valid_files, invalid_files)
	write_debug_summary(debug_summaries)

	print(f"Valid files: {len(valid_files)}")
	print(f"Invalid files: {len(invalid_files)}")
	if skipped_without_timestamp:
		print(f"Skipped files without parseable timestamps: {skipped_without_timestamp}")
	if skipped_outside_window:
		print(f"Skipped files outside date window: {skipped_outside_window}")
	print(f"Wrote {VALID_VIDEO_FILES_PATH}, {INVALID_VIDEO_FILES_PATH}, and {DEBUG_SUMMARY_PATH}")


if __name__ == "__main__":
	main()
