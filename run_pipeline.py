#!/usr/bin/env python3
"""
Rebuild the AukLab 2025 release artefacts in one repeatable run.

By default this runs in dummy mode, so staged release data files are empty
placeholders. It writes outputs under artefacts/data_release/<YYYY-MM-DD>/ with
staged_files/, archives/, and logs/ subdirectories. Plots are written under
artefacts/plots/. Use --real to copy the real release files instead.

The pipeline can refresh the compressed audio file list, run file-level
validation for audio, compressed audio, video, and weather, build the release
manifests, run audio data validity and MAAD soundscape analysis batches,
export the staged release directory, package archives, and produce release
coverage, weather, MAAD, and staged release coverage plots.

By default, file validation scans all available source files, while manifest
building and valid audio/video coverage plots use the date windows in
config/data_release.yaml. Use --validation-start-date and --validation-end-date
to restrict source-file validation without changing release manifests.

Each step writes its own log file in logs/, and the full combined run is written
to run_pipeline_dummy.log or run_pipeline_real.log. Step timings and total
elapsed time are written to run_pipeline_dummy.time or run_pipeline_real.time.

Examples:
	./run_pipeline.py
	./run_pipeline.py --output-dir /media/usb-disk1/2025_auklab_dataset
	./run_pipeline.py --real --output-dir /media/usb-disk1/2025_auklab_dataset
"""

import argparse
import subprocess
import sys
import time
from datetime import date
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parent
DEFAULT_OUTPUT_ROOT = REPO_ROOT / 'artefacts' / 'data_release'
DEFAULT_COMPRESSED_AUDIO_ROOT = Path('/media/usb-disk1/auklab_2025_audio_visual_dataset/2025_auklab_dataset/data/compressed_audio')
DEFAULT_COMPRESSED_AUDIO_EXTENSION = '.opus'
DEFAULT_MIN_COMPRESSED_AUDIO_FILES = 8000
DEFAULT_ARCHIVE_SIZE_GB = 5.0
DEFAULT_PLOTS_DIR = REPO_ROOT / 'artefacts' / 'plots'
DEFAULT_ANALYSIS_FILE_COUNT = 100000
DEFAULT_ANALYSIS_PROCESS_COUNT = 8
DEFAULT_ANALYSIS_SEED = 2025


def parse_args():
	default_output_dir = DEFAULT_OUTPUT_ROOT / date.today().isoformat()
	parser = argparse.ArgumentParser(description='Rebuild release artefacts, staged files, archives, and staged coverage plots.')
	parser.add_argument(
		'--output-dir',
		default=default_output_dir,
		type=Path,
		help=f'Directory for staged_files, archives, and logs. Default: {default_output_dir}',
	)
	parser.add_argument('--real', action='store_true', help='Copy real release files instead of creating dummy placeholder files.')
	parser.add_argument('--archive-size-gb', type=float, default=DEFAULT_ARCHIVE_SIZE_GB)
	parser.add_argument('--compressed-audio-root', type=Path, default=DEFAULT_COMPRESSED_AUDIO_ROOT)
	parser.add_argument('--compressed-audio-extension', default=DEFAULT_COMPRESSED_AUDIO_EXTENSION)
	parser.add_argument('--min-compressed-audio-files', type=int, default=DEFAULT_MIN_COMPRESSED_AUDIO_FILES)
	parser.add_argument('--skip-data-validation', action='store_true', help='Skip source-file audio, compressed audio, video, and weather validation checks.')
	parser.add_argument('--skip-refresh-compressed-list', action='store_true', help='Use the existing compressed_audio_files.txt and valid_compressed_audio_files.txt as-is.')
	parser.add_argument('--skip-analysis', action='store_true', help='Skip audio data validity, MAAD soundscape analysis, and MAAD-derived plots.')
	parser.add_argument('--skip-plots', action='store_true', help='Skip release coverage, weather, MAAD, and staged coverage plots.')
	parser.add_argument('--analysis-file-count', type=int, default=DEFAULT_ANALYSIS_FILE_COUNT, help='Randomly select this many compressed-audio manifest rows for each analysis. A value larger than the manifest size analyzes every row in random order.')
	parser.add_argument('--analysis-process-count', type=int, default=DEFAULT_ANALYSIS_PROCESS_COUNT, help='Number of parallel analysis batches to run for each audio analysis step.')
	parser.add_argument('--analysis-seed', type=int, default=DEFAULT_ANALYSIS_SEED, help='Random seed used by the analysis batch scripts.')
	parser.add_argument('--resume-analysis', action='store_true', help='Resume from existing merged analysis artifacts instead of overwriting them.')
	parser.add_argument('--validation-start-date', help='Only validate source files whose rounded start time is on or after this date/time.')
	parser.add_argument('--validation-end-date', help='Only validate source files whose rounded start time is on or before this date/time.')
	return parser.parse_args()


def validation_date_args(args):
	date_args = []
	if args.validation_start_date:
		date_args.extend(['--start-date', args.validation_start_date])
	if args.validation_end_date:
		date_args.extend(['--end-date', args.validation_end_date])
	return date_args


def analysis_batch_args(args):
	batch_args = [
		'--file-count',
		str(args.analysis_file_count),
		'--process-count',
		str(args.analysis_process_count),
		'--seed',
		str(args.analysis_seed),
	]
	batch_args.append('--resume' if args.resume_analysis else '--overwrite')
	return batch_args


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
	check_date_args = validation_date_args(args)
	analysis_args = analysis_batch_args(args)
	steps = []
	if not args.skip_data_validation:
		steps.extend([
			('check original audio files', [python, 'scripts/file_validity/audio/check_audio_file_validity.py', '--mode', 'original', *check_date_args]),
			('check compressed audio files', [python, 'scripts/file_validity/audio/check_audio_file_validity.py', '--mode', 'compressed', *check_date_args]),
			('check video files', [python, 'scripts/file_validity/video/check_video_file_validity.py', *check_date_args]),
			('check weather files', [python, 'scripts/file_validity/weather/check_weather_file_validity.py', *check_date_args]),
		])

	steps.extend([
		('build data manifests', [python, 'scripts/data_release/build_data_manifest.py', '--compressed-audio']),
	])

	if not args.skip_analysis:
		steps.extend([
			('run audio data validity analysis', [python, 'scripts/analysis/audio/run_audio_data_validity_batches.py', *analysis_args]),
			('run MAAD soundscape analysis', [python, 'scripts/analysis/audio/run_audio_maad_analysis_batches.py', *analysis_args]),
		])

	steps.extend([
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
	])

	if not args.skip_plots:
		plot_command = [
			python,
			'scripts/plots/produce_plots.py',
			'--staged-files-dir',
			str(staged_files_dir),
			'--output-dir',
			str(plots_dir),
			'--no-ecological-events',
		]
		if args.skip_analysis:
			plot_command.append('--skip-maad')

		steps.append(('plot release coverage', plot_command))
	return steps


def main():
	args = parse_args()
	output_dir = args.output_dir.expanduser().resolve()
	staged_files_dir = output_dir / 'staged_files'
	archives_dir = output_dir / 'archives'
	logs_dir = output_dir / 'logs'
	plots_dir = DEFAULT_PLOTS_DIR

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
	print(f'Data validation: {"skipped" if args.skip_data_validation else "enabled"}')
	print(f'Compressed audio list refresh: {"skipped" if args.skip_refresh_compressed_list else "enabled"}')
	print(f'Analysis: {"skipped" if args.skip_analysis else "enabled"}')
	print(f'Plots: {"skipped" if args.skip_plots else "enabled"}')
	if not args.skip_analysis:
		print(f'Analysis file count: {args.analysis_file_count}')
		print(f'Analysis process count: {args.analysis_process_count}')
		print(f'Analysis seed: {args.analysis_seed}')
		print(f'Analysis output mode: {"resume" if args.resume_analysis else "overwrite"}')
	if args.validation_start_date or args.validation_end_date:
		print(f'Validation date window: {args.validation_start_date or "unbounded"} to {args.validation_end_date or "unbounded"}')
	else:
		print('Validation date window: unbounded')

	started_at = time.perf_counter()
	step_timings = []
	with pipeline_log_path.open('w') as pipeline_log:
		pipeline_log.write(f'Run mode: {run_mode}\n')
		pipeline_log.write(f'Output directory: {output_dir}\n')
		pipeline_log.write(f'Staged files: {staged_files_dir}\n')
		pipeline_log.write(f'Archives: {archives_dir}\n')
		pipeline_log.write(f'Plots: {plots_dir}\n')
		pipeline_log.write(f'Logs: {logs_dir}\n')
		pipeline_log.write(f'Data validation: {"skipped" if args.skip_data_validation else "enabled"}\n')
		pipeline_log.write(f'Compressed audio list refresh: {"skipped" if args.skip_refresh_compressed_list else "enabled"}\n')
		pipeline_log.write(f'Analysis: {"skipped" if args.skip_analysis else "enabled"}\n')
		pipeline_log.write(f'Plots: {"skipped" if args.skip_plots else "enabled"}\n')
		if not args.skip_analysis:
			pipeline_log.write(f'Analysis file count: {args.analysis_file_count}\n')
			pipeline_log.write(f'Analysis process count: {args.analysis_process_count}\n')
			pipeline_log.write(f'Analysis seed: {args.analysis_seed}\n')
			pipeline_log.write(f'Analysis output mode: {"resume" if args.resume_analysis else "overwrite"}\n')
		if args.validation_start_date or args.validation_end_date:
			pipeline_log.write(f'Validation date window: {args.validation_start_date or "unbounded"} to {args.validation_end_date or "unbounded"}\n')
		else:
			pipeline_log.write('Validation date window: unbounded\n')


		if not args.skip_refresh_compressed_list:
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