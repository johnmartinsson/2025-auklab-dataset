import argparse
import subprocess
import sys
import time
from pathlib import Path

REPO_ROOT = next(parent for parent in Path(__file__).resolve().parents if (parent / 'src').is_dir())
if str(REPO_ROOT) not in sys.path:
	sys.path.insert(0, str(REPO_ROOT))

from src.common import artifact_path


DEFAULT_COMPRESSED_AUDIO_ROOT = Path('/media/usb-disk1/auklab_2025_audio_visual_dataset/main_data/data/audio')
COMPRESSED_AUDIO_FILES_PATH = artifact_path('file_validity.compressed_audio_files')


def run_step(command):
	print(f"\n$ {' '.join(str(part) for part in command)}", flush=True)
	started_at = time.perf_counter()
	subprocess.run(command, check=True, cwd=REPO_ROOT)
	elapsed_seconds = time.perf_counter() - started_at
	print(f"Finished in {elapsed_seconds / 60:.1f} minutes", flush=True)


def refresh_compressed_audio_list(audio_root, output_path, extension, min_file_count):
	if not audio_root.exists():
		raise FileNotFoundError(f"Compressed audio root does not exist: {audio_root}")

	paths = sorted(path for path in audio_root.rglob(f'*{extension}') if path.is_file())
	if len(paths) < min_file_count:
		raise RuntimeError(
			f"Found {len(paths)} compressed audio files under {audio_root}, "
			f"which is fewer than the expected minimum of {min_file_count}."
		)

	output_path.parent.mkdir(parents=True, exist_ok=True)
	with output_path.open('w') as f:
		for path in paths:
			f.write(f'{path}\n')

	print(f"Wrote {output_path} with {len(paths)} compressed audio files", flush=True)
	return len(paths)


def main():
	parser = argparse.ArgumentParser(description='Build final data release manifests, staged files, and zip archives.')
	parser.add_argument('--stage-files-output-dir', required=True, help='Directory where main_data/ and complementary_data/ will be staged.')
	parser.add_argument('--archive-output-dir', help='Directory for zip archives. Defaults to a sibling archives/ directory next to --stage-files-output-dir.')
	parser.add_argument('--archive-size-gb', type=float, default=2.5, help='Target maximum archive chunk size in GB.')
	parser.add_argument('--compressed-audio-root', type=Path, default=DEFAULT_COMPRESSED_AUDIO_ROOT)
	parser.add_argument('--compressed-audio-extension', default='.opus')
	parser.add_argument('--min-compressed-audio-files', type=int, default=8000)
	parser.add_argument('--skip-refresh-compressed-list', action='store_true', help='Use the existing compressed_audio_files.txt and valid_compressed_audio_files.txt as-is.')
	parser.add_argument('--dummy', action='store_true', help='Create empty placeholder files instead of copying real release files.')
	parser.add_argument('--start-date', help='Override release start date for manifest building.')
	parser.add_argument('--end-date', help='Override release end date for manifest building.')
	args = parser.parse_args()

	python = sys.executable
	stage_files_output_dir = Path(args.stage_files_output_dir).expanduser().resolve()
	archive_output_dir = Path(args.archive_output_dir).expanduser().resolve() if args.archive_output_dir else stage_files_output_dir.parent / 'archives'

	if not args.skip_refresh_compressed_list:
		refresh_compressed_audio_list(
			args.compressed_audio_root,
			COMPRESSED_AUDIO_FILES_PATH,
			args.compressed_audio_extension,
			args.min_compressed_audio_files,
		)
		run_step([python, 'scripts/file_validity/audio/check_audio_file_validity.py', '--mode', 'compressed'])

	date_args = []
	if args.start_date:
		date_args.extend(['--start-date', args.start_date])
	if args.end_date:
		date_args.extend(['--end-date', args.end_date])

	run_step([python, 'scripts/data_release/build_main_data_manifest.py', '--compressed-audio', *date_args])
	run_step([python, 'scripts/data_release/build_complementary_data_manifest.py', *date_args])

	export_command = [python, 'scripts/data_release/export_data.py', str(stage_files_output_dir)]
	if not args.dummy:
		export_command.append('--real')
	run_step(export_command)

	package_command = [
		python,
		'scripts/data_release/package_data.py',
		str(stage_files_output_dir),
		'--archive-size-gb',
		str(args.archive_size_gb),
	]
	package_command.extend(['--output-dir', str(archive_output_dir)])
	run_step(package_command)


if __name__ == '__main__':
	main()