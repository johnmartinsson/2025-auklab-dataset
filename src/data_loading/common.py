import csv
import importlib
import random
from datetime import datetime

from src.common import bytes_to_gb, parse_config_datetime


class DataLoader:
    def __init__(self, manifest_path, rows=None):
        self.manifest_path = manifest_path
        self.rows = rows if rows is not None else self.read_manifest(manifest_path)

    def __iter__(self):
        return iter(self.rows)

    def progress(self, rows=None, show_progress=False, desc=None, total=None):
        rows = self.rows if rows is None else rows
        if not show_progress:
            return rows

        tqdm = importlib.import_module('tqdm').tqdm
        return tqdm(rows, desc=desc, total=total)

    def __len__(self):
        return len(self.rows)

    def __getitem__(self, index):
        return self.rows[index]

    def read_manifest(self, manifest_path):
        with open(manifest_path, 'r', newline='') as f:
            return [self.prepare_row(row) for row in csv.DictReader(f)]

    def prepare_row(self, row):
        row = dict(row)
        row['start_time'] = datetime.fromisoformat(row['start_time'])
        row['file_size_bytes'] = int(row['file_size_bytes'])
        return row

    def filter_date_range(self, start_date=None, end_date=None):
        start_date = parse_config_datetime(start_date) if start_date else None
        end_date = parse_config_datetime(end_date, is_end=True) if end_date else None
        rows = []

        for row in self.rows:
            if start_date and row['start_time'] < start_date:
                continue
            if end_date and row['start_time'] > end_date:
                continue
            rows.append(row)

        return self.__class__(self.manifest_path, rows=rows)

    def random_sample(self, n, seed=None):
        random_generator = random.Random(seed)
        rows = random_generator.sample(self.rows, min(n, len(self.rows)))
        return self.__class__(self.manifest_path, rows=rows)

    def total_size_bytes(self):
        return sum(row['file_size_bytes'] for row in self.rows)

    def summary(self):
        return {
            'manifest_path': self.manifest_path,
            'file_count': len(self.rows),
            'total_size_bytes': self.total_size_bytes(),
            'total_size_gb': bytes_to_gb(self.total_size_bytes()),
        }

    def print_summary(self):
        summary = self.summary()
        print(f"Manifest: {summary['manifest_path']}")
        print(f"Files: {summary['file_count']}")
        print(f"Total size GB: {summary['total_size_gb']:.2f}")