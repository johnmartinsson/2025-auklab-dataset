import argparse
import os
import subprocess
import sys
from pathlib import Path

import yaml

REPO_ROOT = next(parent for parent in Path(__file__).resolve().parents if (parent / 'src').is_dir())
if str(REPO_ROOT) not in sys.path:
	sys.path.insert(0, str(REPO_ROOT))

from src.common import artifact_path, load_line_list, media_file_start_time, parse_config_datetime


VALID_AUDIO_FILES_PATH = artifact_path('file_validity.valid_audio_files')
COMPRESSED_AUDIO_FILES_PATH = artifact_path('file_validity.compressed_audio_files')
DATA_RELEASE_CONFIG_PATH = 'config/data_release.yaml'


def compressed_file_path(input_file_path, output_dir, extension):
	file_name = os.path.splitext(os.path.basename(input_file_path))[0] + extension
	return os.path.join(output_dir, file_name)


def compress_audio_file(input_file_path, output_file_path, ffmpeg_args):
	command = [
		'ffmpeg',
		'-y',
		'-hide_banner',
		'-loglevel', 'error',
		'-i', input_file_path,
		*ffmpeg_args,
		output_file_path,
	]
	subprocess.run(command, check=True)


def selected_audio_files(start_date=None, end_date=None, file_paths=None):
	if file_paths:
		return file_paths

	selected_paths = []
	for input_file_path in load_line_list(VALID_AUDIO_FILES_PATH):
		start_time = media_file_start_time(input_file_path, 'audio')
		if start_time is None:
			continue
		if start_date is not None and start_time < start_date:
			continue
		if end_date is not None and start_time > end_date:
			continue
		selected_paths.append(input_file_path)

	return selected_paths


def compress_valid_audio_files(output_dir, config, start_date=None, end_date=None, file_paths=None, write_outputs=True):
	os.makedirs(output_dir, exist_ok=True)
	compression_config = config['main_data']['audio']['compression']
	extension = compression_config['extension']
	ffmpeg_args = compression_config['ffmpeg_args']
	compressed_files = []

	for input_file_path in selected_audio_files(start_date, end_date, file_paths):
		output_file_path = compressed_file_path(input_file_path, output_dir, extension)
		compress_audio_file(input_file_path, output_file_path, ffmpeg_args)
		compressed_files.append(output_file_path)

	if write_outputs:
		os.makedirs(os.path.dirname(COMPRESSED_AUDIO_FILES_PATH), exist_ok=True)
		with open(COMPRESSED_AUDIO_FILES_PATH, 'w') as f:
			for file_path in compressed_files:
				f.write(file_path + '\n')

	return len(compressed_files)


def main():
	parser = argparse.ArgumentParser(description='Compress valid audio files for data release.')
	parser.add_argument('output_dir')
	parser.add_argument('--start-date')
	parser.add_argument('--end-date')
	parser.add_argument('--file-paths', nargs='+', help='Compress these source WAV files instead of scanning the valid audio index.')
	parser.add_argument('--no-write-outputs', action='store_true', help='Create compressed files without rewriting generated manifests or valid-file lists.')
	args = parser.parse_args()

	with open(DATA_RELEASE_CONFIG_PATH, 'r') as f:
		config = yaml.safe_load(f)

	start_date = parse_config_datetime(args.start_date) if args.start_date else None
	end_date = parse_config_datetime(args.end_date, is_end=True) if args.end_date else None
	file_count = compress_valid_audio_files(
		args.output_dir,
		config,
		start_date,
		end_date,
		file_paths=args.file_paths,
		write_outputs=not args.no_write_outputs,
	)
	print(f"Compressed audio files: {file_count}")
	if args.no_write_outputs:
		print("Did not rewrite generated manifests or valid-file lists")
	else:
		print(f"Wrote {COMPRESSED_AUDIO_FILES_PATH}")


if __name__ == "__main__":
	main()