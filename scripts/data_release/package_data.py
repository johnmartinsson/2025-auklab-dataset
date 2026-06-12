import argparse
import sys
from pathlib import Path

REPO_ROOT = next(parent for parent in Path(__file__).resolve().parents if (parent / 'src').is_dir())
if str(REPO_ROOT) not in sys.path:
	sys.path.insert(0, str(REPO_ROOT))

from src.data_release.packaging import package_releases


def main():
	parser = argparse.ArgumentParser(description='Package staged data release directories into zip archives.')
	parser.add_argument('staged_output_dir')
	parser.add_argument('--archive-size-gb', '--target-archive-size-gb', dest='archive_size_gb', type=float, default=2.5)
	parser.add_argument('--output-dir')
	args = parser.parse_args()

	staged_root = Path(args.staged_output_dir)
	output_dir = Path(args.output_dir) if args.output_dir else staged_root / 'archives'
	target_size_bytes = int(args.archive_size_gb * 1_000_000_000)

	results = package_releases(staged_root, output_dir, target_size_bytes)
	for result in results:
		print(f"{result['release_name']} archives: {len(result['archive_records'])}")
		print(f"{result['release_name']} estimated size GB: {result['total_size'] / 1_000_000_000:.2f}")
		if result['missing_size_count']:
			print(f"{result['release_name']} files missing manifest size: {result['missing_size_count']}")
		for archive_record in result['archive_records']:
			print(output_dir / archive_record['archive_name'])

	print(output_dir / 'README.md')
	print(output_dir / 'archives.csv')
	print(output_dir / 'SHA256SUMS.txt')


if __name__ == "__main__":
	main()