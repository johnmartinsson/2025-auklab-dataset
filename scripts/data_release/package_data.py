import argparse
import csv
import sys
from pathlib import Path
from zipfile import ZIP_STORED, ZipFile

REPO_ROOT = next(parent for parent in Path(__file__).resolve().parents if (parent / 'src').is_dir())
if str(REPO_ROOT) not in sys.path:
	sys.path.insert(0, str(REPO_ROOT))

from src.common import artifact_path


RELEASE_NAMES = ['main_data', 'complementary_data']
MAIN_AUDIO_COMPRESSION_RATIO = 0.04
MAIN_AUDIO_MANIFEST = artifact_path('release_manifests.main_data_audio_manifest')

RELEASE_MANIFESTS = {
	'main_data': [
		(artifact_path('release_manifests.main_data_audio_manifest'), 'audio', '.opus', MAIN_AUDIO_COMPRESSION_RATIO, 'data'),
		(artifact_path('release_manifests.main_data_video_manifest'), 'video', '.mkv', 1.0, 'data'),
		(artifact_path('release_manifests.main_data_weather_manifest'), 'weather', '.db', 1.0, 'data'),
	],
	'complementary_data': [
		(artifact_path('release_manifests.complementary_data_audio_manifest'), 'audio', '.wav', 1.0, 'data'),
	],
}


def release_path(row, modality, extension, root_dir):
	date_dir = row['start_time'][:10]
	file_name = Path(row['file_name']).stem + extension
	parts = []
	if root_dir:
		parts.append(root_dir)
	parts.extend([modality, date_dir, file_name])
	return '/'.join(parts)


def read_manifest_sizes(release_name):
	estimated_sizes = {}
	for manifest_name, modality, extension, multiplier, root_dir in RELEASE_MANIFESTS[release_name]:
		manifest_path = Path(manifest_name)
		with open(manifest_path, 'r', newline='') as f:
			for row in csv.DictReader(f):
				row_multiplier = multiplier
				if manifest_name == MAIN_AUDIO_MANIFEST and Path(row['file_name']).suffix == extension:
					row_multiplier = 1.0

				size_bytes = int(int(row['file_size_bytes']) * row_multiplier)
				estimated_sizes[release_path(row, modality, extension, root_dir)] = size_bytes

	return estimated_sizes


def release_files(release_root, subdir):
	root = release_root / subdir
	if not root.exists():
		return []
	return sorted(path for path in root.rglob('*') if path.is_file())


def split_into_chunks(files, release_root, estimated_sizes, target_size_bytes):
	chunks = []
	current_chunk = []
	current_size = 0
	missing_size_count = 0
	total_size = 0

	for path in files:
		rel_path = path.relative_to(release_root).as_posix()
		if rel_path in estimated_sizes:
			estimated_size = estimated_sizes[rel_path]
		else:
			estimated_size = path.stat().st_size
			missing_size_count += 1

		if current_chunk and current_size + estimated_size > target_size_bytes:
			chunks.append(current_chunk)
			current_chunk = []
			current_size = 0

		current_chunk.append(path)
		current_size += estimated_size
		total_size += estimated_size

	if current_chunk:
		chunks.append(current_chunk)

	return chunks, total_size, missing_size_count


def write_archive(archive_path, release_name, release_root, metadata_files, data_files):
	with ZipFile(archive_path, 'w', compression=ZIP_STORED, allowZip64=True) as archive:
		for path in metadata_files + data_files:
			rel_path = path.relative_to(release_root).as_posix()
			archive.write(path, f"{release_name}/{rel_path}")


def package_release(staged_root, output_dir, release_name, target_size_bytes):
	release_root = staged_root / release_name
	if not release_root.exists():
		return [], 0, 0

	output_dir.mkdir(parents=True, exist_ok=True)
	for old_archive in output_dir.glob(f"{release_name}_part_*.zip"):
		old_archive.unlink()

	estimated_sizes = read_manifest_sizes(release_name)
	metadata_files = release_files(release_root, 'metadata')
	data_files = release_files(release_root, 'data')
	chunks, total_size, missing_size_count = split_into_chunks(data_files, release_root, estimated_sizes, target_size_bytes)
	if not chunks:
		chunks = [[]]

	archive_paths = []
	for index, chunk in enumerate(chunks, start=1):
		archive_path = output_dir / f"{release_name}_part_{index:03d}.zip"
		write_archive(archive_path, release_name, release_root, metadata_files, chunk)
		archive_paths.append(archive_path)

	return archive_paths, total_size, missing_size_count


def main():
	parser = argparse.ArgumentParser(description='Package staged data release directories into zip archives.')
	parser.add_argument('staged_output_dir')
	parser.add_argument('--archive-size-gb', '--target-archive-size-gb', dest='archive_size_gb', type=float, default=2.5)
	parser.add_argument('--output-dir')
	args = parser.parse_args()

	staged_root = Path(args.staged_output_dir)
	output_dir = Path(args.output_dir) if args.output_dir else staged_root / 'archives'
	target_size_bytes = int(args.archive_size_gb * 1_000_000_000)

	for release_name in RELEASE_NAMES:
		archive_paths, total_size, missing_size_count = package_release(staged_root, output_dir, release_name, target_size_bytes)
		print(f"{release_name} archives: {len(archive_paths)}")
		print(f"{release_name} estimated size GB: {total_size / 1_000_000_000:.2f}")
		if missing_size_count:
			print(f"{release_name} files missing manifest size: {missing_size_count}")
		for archive_path in archive_paths:
			print(archive_path)


if __name__ == "__main__":
	main()