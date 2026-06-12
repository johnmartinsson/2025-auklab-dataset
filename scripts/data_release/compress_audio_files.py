import argparse
import os
import subprocess
import sys
from pathlib import Path

import yaml

REPO_ROOT = next(parent for parent in Path(__file__).resolve().parents if (parent / 'src').is_dir())
if str(REPO_ROOT) not in sys.path:
	sys.path.insert(0, str(REPO_ROOT))

from src.common import artifact_path, load_line_list, make_file_manifest_row, parse_config_datetime, parse_file_start_time, write_manifest


VALID_AUDIO_FILES_PATH = artifact_path('file_validity.valid_audio_files')
VALID_COMPRESSED_AUDIO_FILES_PATH = artifact_path('file_validity.valid_compressed_audio_files')
DATA_RELEASE_CONFIG_PATH = 'config/data_release.yaml'
COMPRESSED_AUDIO_MANIFEST_PATH = artifact_path('release_manifests.compressed_audio_manifest')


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


def compress_valid_audio_files(output_dir, config, start_date=None, end_date=None):
	os.makedirs(output_dir, exist_ok=True)
	compression_config = config['main_data']['audio']['compression']
	extension = compression_config['extension']
	ffmpeg_args = compression_config['ffmpeg_args']
	manifest_rows = []

	for input_file_path in load_line_list(VALID_AUDIO_FILES_PATH):
		start_time = parse_file_start_time(input_file_path)
		if start_time is None:
			continue
		if start_date is not None and start_time < start_date:
			continue
		if end_date is not None and start_time > end_date:
			continue

		output_file_path = compressed_file_path(input_file_path, output_dir, extension)
		compress_audio_file(input_file_path, output_file_path, ffmpeg_args)
		manifest_rows.append(make_file_manifest_row(output_file_path, start_time))

	write_manifest(COMPRESSED_AUDIO_MANIFEST_PATH, manifest_rows)
	os.makedirs(os.path.dirname(VALID_COMPRESSED_AUDIO_FILES_PATH), exist_ok=True)
	with open(VALID_COMPRESSED_AUDIO_FILES_PATH, 'w') as f:
		for row in manifest_rows:
			f.write(row['file_path'] + '\n')

	return len(manifest_rows)


def main():
	parser = argparse.ArgumentParser(description='Compress valid audio files for data release.')
	parser.add_argument('output_dir')
	parser.add_argument('--start-date')
	parser.add_argument('--end-date')
	args = parser.parse_args()

	with open(DATA_RELEASE_CONFIG_PATH, 'r') as f:
		config = yaml.safe_load(f)

	start_date = parse_config_datetime(args.start_date) if args.start_date else None
	end_date = parse_config_datetime(args.end_date, is_end=True) if args.end_date else None
	file_count = compress_valid_audio_files(args.output_dir, config, start_date, end_date)
	print(f"Compressed audio files: {file_count}")
	print(f"Wrote {COMPRESSED_AUDIO_MANIFEST_PATH}")
	print(f"Wrote {VALID_COMPRESSED_AUDIO_FILES_PATH}")


if __name__ == "__main__":
	main()