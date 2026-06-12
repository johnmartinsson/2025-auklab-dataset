import argparse
import shutil
import sys
from pathlib import Path

REPO_ROOT = next(parent for parent in Path(__file__).resolve().parents if (parent / 'src').is_dir())
if str(REPO_ROOT) not in sys.path:
	sys.path.insert(0, str(REPO_ROOT))

from src.common import DEFAULT_ARTIFACT_PATHS_CONFIG_PATH, load_artifact_paths


DEFAULT_FILES_TO_MOVE_PATH = REPO_ROOT / 'files_to_move.txt'


def parse_files_to_move(path):
	moves = []
	with open(path, 'r') as f:
		for line_number, line in enumerate(f, start=1):
			line = line.strip()
			if not line or line.startswith('#'):
				continue

			parts = line.split('\t')
			if len(parts) != 2:
				raise ValueError(f'Expected two tab-separated columns in {path} line {line_number}: {line}')

			source_path, artifact_key = parts
			moves.append((Path(source_path), artifact_key))

	return moves


def print_move(source_path, target_path, status):
	print(f'{status}: {source_path} -> {target_path}')


def main():
	parser = argparse.ArgumentParser(description='Move root-level generated artifacts into configured artifact directories.')
	parser.add_argument('--config-path', type=Path, default=DEFAULT_ARTIFACT_PATHS_CONFIG_PATH)
	parser.add_argument('--files-to-move', type=Path, default=DEFAULT_FILES_TO_MOVE_PATH)
	parser.add_argument('--execute', action='store_true', help='Actually create directories and move files. Defaults to preview only.')
	parser.add_argument('--overwrite', action='store_true', help='Allow replacing an existing configured destination when executing.')
	args = parser.parse_args()

	artifact_paths = load_artifact_paths(args.config_path, repo_root=REPO_ROOT)
	moves = parse_files_to_move(args.files_to_move)
	dry_run = not args.execute

	print('DRY RUN: no files will be moved' if dry_run else 'EXECUTE: moving files')

	missing_count = 0
	conflict_count = 0
	moved_count = 0
	planned_count = 0

	for source_path, artifact_key in moves:
		if artifact_key not in artifact_paths:
			raise KeyError(f'Unknown artifact key in {args.files_to_move}: {artifact_key}')

		source_path = source_path if source_path.is_absolute() else REPO_ROOT / source_path
		target_path = artifact_paths[artifact_key]

		if not source_path.exists():
			missing_count += 1
			print_move(source_path, target_path, 'MISSING')
			continue

		if target_path.exists() and not args.overwrite:
			conflict_count += 1
			print_move(source_path, target_path, 'EXISTS')
			continue

		planned_count += 1
		if dry_run:
			print_move(source_path, target_path, 'MOVE')
			continue

		target_path.parent.mkdir(parents=True, exist_ok=True)
		if target_path.exists() and args.overwrite:
			target_path.unlink()
		shutil.move(str(source_path), str(target_path))
		moved_count += 1
		print_move(source_path, target_path, 'MOVED')

	print()
	print(f'Planned moves: {planned_count}')
	print(f'Moved files: {moved_count}')
	print(f'Missing sources: {missing_count}')
	print(f'Existing destinations: {conflict_count}')

	if dry_run:
		print('Run again with --execute to move files after reviewing this output.')


if __name__ == '__main__':
	main()