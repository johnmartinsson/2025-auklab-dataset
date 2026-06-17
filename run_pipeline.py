#!/usr/bin/env python3
"""
Rebuild the AukLab 2025 release artefacts in one repeatable run.

By default this runs in dummy mode, so staged release data files are empty
placeholders. It writes outputs under artefacts/data_release/<YYYY-MM-DD>/ with
staged_files/, archives/, plots/, and logs/ subdirectories. Use --real to copy
the real release files instead.

The pipeline refreshes the compressed audio file list, runs file-level
validation for audio, compressed audio, video, and weather, builds the main and
complementary release manifests, exports staged release directories, packages
archives, and produces valid audio/video coverage plots plus staged release
coverage plots. It intentionally skips data-level checks and analysis-derived
plots such as weather and MAAD.

By default, file validation, manifest building, and valid audio/video coverage
plots are restricted to the release date window 2025-05-13 through 2025-07-16.

Each step writes its own log file in logs/, and the full combined run is written
to run_pipeline_dummy.log or run_pipeline_real.log. Step timings and total
elapsed time are written to run_pipeline_dummy.time or run_pipeline_real.time.

Examples:
	./run_pipeline.py
	./run_pipeline.py --output-dir /media/usb-disk1/auklab_2025_data_release
	./run_pipeline.py --real --output-dir /media/usb-disk1/auklab_2025_data_release
"""

import argparse
import subprocess
import sys
import time
from datetime import date
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parent
DEFAULT_OUTPUT_ROOT = REPO_ROOT / 'artefacts' / 'data_release'
DEFAULT_COMPRESSED_AUDIO_ROOT = Path('/media/usb-disk1/auklab_2025_audio_visual_dataset/main_data/data/audio')
DEFAULT_COMPRESSED_AUDIO_EXTENSION = '.opus'
DEFAULT_MIN_COMPRESSED_AUDIO_FILES = 8000
DEFAULT_ARCHIVE_SIZE_GB = 5.0
DEFAULT_COVERAGE_START_DATE = '2025-05-13'
DEFAULT_COVERAGE_END_DATE = '2025-07-16'


def parse_args():
	default_output_dir = DEFAULT_OUTPUT_ROOT / date.today().isoformat()
	parser = argparse.ArgumentParser(description='Rebuild release artefacts, staged files, archives, and staged coverage plots.')
	parser.add_argument(
		'--output-dir',
		default=default_output_dir,
		type=Path,
		help=f'Directory for staged_files, archives, logs, and plots. Default: {default_output_dir}',
	)
	parser.add_argument('--real', action='store_true', help='Copy real release files instead of creating dummy placeholder files.')
	parser.add_argument('--archive-size-gb', type=float, default=DEFAULT_ARCHIVE_SIZE_GB)
	parser.add_argument('--compressed-audio-root', type=Path, default=DEFAULT_COMPRESSED_AUDIO_ROOT)
	parser.add_argument('--compressed-audio-extension', default=DEFAULT_COMPRESSED_AUDIO_EXTENSION)
	parser.add_argument('--min-compressed-audio-files', type=int, default=DEFAULT_MIN_COMPRESSED_AUDIO_FILES)
	parser.add_argument('--start-date', default=DEFAULT_COVERAGE_START_DATE, help='Release date-window start for validation, manifests, and coverage plots.')
	parser.add_argument('--end-date', default=DEFAULT_COVERAGE_END_DATE, help='Release date-window end for validation, manifests, and coverage plots.')
	return parser.parse_args()


def log_file_name(step_name):
	return step_name.replace(' ', '_').replace('/', '_') + '.log'


def run_step(step_name, command, logs_dir, pipeline_log):
	log_path = logs_dir / log_file_name(step_name)
	command_text = ' '.join(str(part) for part in command)
	started_at = time.perf_counter()

	print(f"\n== {step_name} ==")
	print(f"$ {command_text}")
	pipeline_log.write(f"\n== {step_name} ==\n")
	pipeline_log.write(f"$ {command_text}\n")
	pipeline_log.flush()

	with log_path.open('w') as step_log:
		step_log.write(f"$ {command_text}\n\n")
		process = subprocess.Popen(
			command,
			cwd=REPO_ROOT,
			stdout=subprocess.PIPE,
			stderr=subprocess.STDOUT,
			text=True,
			bufsize=1,
		)

		for line in process.stdout:
			print(line, end='')
			step_log.write(line)
			pipeline_log.write(line)

		return_code = process.wait()
		elapsed_seconds = time.perf_counter() - started_at
		result_line = f"{step_name} finished with exit code {return_code} in {elapsed_seconds / 60:.1f} minutes\n"
		print(result_line, end='')
		step_log.write('\n' + result_line)
		pipeline_log.write('\n' + result_line)
		pipeline_log.flush()

	if return_code != 0:
		raise SystemExit(return_code)

	return elapsed_seconds


def refresh_compressed_audio_list(audio_root, output_path, extension, min_file_count):
	if not audio_root.exists():
		raise FileNotFoundError(f'Compressed audio root does not exist: {audio_root}')

	paths = sorted(path for path in audio_root.rglob(f'*{extension}') if path.is_file())
	if len(paths) < min_file_count:
		raise RuntimeError(
			f'Found {len(paths)} compressed audio files under {audio_root}, '
			f'which is fewer than the expected minimum of {min_file_count}.'
		)

	output_path.parent.mkdir(parents=True, exist_ok=True)
	with output_path.open('w') as output_file:
		for path in paths:
			output_file.write(f'{path}\n')

	print(f'Wrote {output_path} with {len(paths)} compressed audio files')
	return len(paths)


def pipeline_steps(args, staged_files_dir, archives_dir, plots_dir):
	python = sys.executable
	real_export_args = ['--real'] if args.real else []
	date_args = ['--start-date', args.start_date, '--end-date', args.end_date]
	return [
		('check original audio files', [python, 'scripts/file_validity/audio/check_audio_file_validity.py', '--mode', 'original', *date_args]),
		('check compressed audio files', [python, 'scripts/file_validity/audio/check_audio_file_validity.py', '--mode', 'compressed', *date_args]),
		('check video files', [python, 'scripts/file_validity/video/check_video_file_validity.py', *date_args]),
		('check weather files', [python, 'scripts/file_validity/weather/check_weather_file_validity.py', *date_args]),
		('build main data manifests', [python, 'scripts/data_release/build_main_data_manifest.py', '--compressed-audio', *date_args]),
		('build complementary data manifest', [python, 'scripts/data_release/build_complementary_data_manifest.py', *date_args]),
		('export staged release files', [python, 'scripts/data_release/export_data.py', str(staged_files_dir), *real_export_args]),
		(
			'package release archives',
			[
				python,
				'scripts/data_release/package_data.py',
				str(staged_files_dir),
				'--output-dir',
				str(archives_dir),
				'--archive-size-gb',
				str(args.archive_size_gb),
			],
		),
		(
			'plot release coverage',
			[
				python,
				'scripts/plots/produce_plots.py',
				'--staged-files-dir',
				str(staged_files_dir),
				'--output-dir',
				str(plots_dir),
				'--coverage-start-date',
				args.start_date,
				'--coverage-end-date',
				args.end_date,
				'--skip-maad',
				'--no-weather',
				'--no-ecological-events',
			],
		),
	]


def main():
	args = parse_args()
	output_dir = args.output_dir.expanduser().resolve()
	staged_files_dir = output_dir / 'staged_files'
	archives_dir = output_dir / 'archives'
	logs_dir = output_dir / 'logs'
	plots_dir = output_dir / 'plots'

	for directory in (staged_files_dir, archives_dir, logs_dir, plots_dir):
		directory.mkdir(parents=True, exist_ok=True)

	run_mode = 'real' if args.real else 'dummy'
	pipeline_log_path = logs_dir / f'run_pipeline_{run_mode}.log'
	pipeline_time_path = logs_dir / f'run_pipeline_{run_mode}.time'
	compressed_audio_files_path = REPO_ROOT / 'artefacts' / 'file_validity' / 'audio' / 'compressed_audio_files.txt'

	print(f'Run mode: {run_mode}')
	print(f'Output directory: {output_dir}')
	print(f'Staged files: {staged_files_dir}')
	print(f'Archives: {archives_dir}')
	print(f'Plots: {plots_dir}')
	print(f'Logs: {logs_dir}')
	print(f'Date window: {args.start_date} to {args.end_date}')

	started_at = time.perf_counter()
	step_timings = []
	with pipeline_log_path.open('w') as pipeline_log:
		pipeline_log.write(f'Run mode: {run_mode}\n')
		pipeline_log.write(f'Output directory: {output_dir}\n')
		pipeline_log.write(f'Staged files: {staged_files_dir}\n')
		pipeline_log.write(f'Archives: {archives_dir}\n')
		pipeline_log.write(f'Plots: {plots_dir}\n')
		pipeline_log.write(f'Logs: {logs_dir}\n')
		pipeline_log.write(f'Date window: {args.start_date} to {args.end_date}\n')

		refresh_started_at = time.perf_counter()
		compressed_count = refresh_compressed_audio_list(
			args.compressed_audio_root.expanduser().resolve(),
			compressed_audio_files_path,
			args.compressed_audio_extension,
			args.min_compressed_audio_files,
		)
		refresh_seconds = time.perf_counter() - refresh_started_at
		step_timings.append(('refresh compressed audio list', refresh_seconds))
		pipeline_log.write(
			f"\n== refresh compressed audio list ==\n"
			f"Wrote {compressed_audio_files_path} with {compressed_count} compressed audio files\n"
			f"refresh compressed audio list finished with exit code 0 in {refresh_seconds / 60:.1f} minutes\n"
		)

		for step_name, command in pipeline_steps(args, staged_files_dir, archives_dir, plots_dir):
			elapsed_seconds = run_step(step_name, command, logs_dir, pipeline_log)
			step_timings.append((step_name, elapsed_seconds))

	elapsed_seconds = time.perf_counter() - started_at
	pipeline_time_path.write_text(
		f'run_mode: {run_mode}\n'
		f'output_dir: {output_dir}\n'
		f'elapsed_seconds: {elapsed_seconds:.3f}\n'
		f'elapsed_minutes: {elapsed_seconds / 60:.3f}\n'
		+ ''.join(f'step.{step_name.replace(" ", "_")}.seconds: {seconds:.3f}\n' for step_name, seconds in step_timings)
	)

	print(f'Pipeline finished in {elapsed_seconds / 60:.1f} minutes')
	print(f'Wrote {pipeline_log_path}')
	print(f'Wrote {pipeline_time_path}')


if __name__ == '__main__':
	main()