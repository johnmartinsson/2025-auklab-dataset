import runpy
from pathlib import Path


if __name__ == '__main__':
    runpy.run_path(
        str(Path(__file__).resolve().parent / 'plots' / 'produce_plots.py'),
        run_name='__main__',
    )