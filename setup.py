# Placeholder setup.py for package installation
from setuptools import setup, find_packages

setup(
    name="auklab-2025-dataset",
    version="1.0.0",
    description="Tools and utilities for the AukLab 2025 audio-visual seabird dataset",
    author="John Martinsson et al.",
    packages=find_packages(),
    python_requires=">=3.9",
    install_requires=[
        "numpy>=1.21.0",
        "pandas>=1.3.0",
        "scipy>=1.7.0",
        "pyarrow",
        "librosa>=0.9.0",
        "soundfile>=0.11.0",
        "opencv-python>=4.5.0",
        "ffmpeg-python>=0.2.0",
        "sqlalchemy>=1.4.0",
        "matplotlib>=3.4.0",
        "seaborn>=0.11.0",
        "plotly>=5.0.0",
        "pyyaml>=5.4.0",
        "tqdm>=4.62.0",
        "loguru>=0.6.0",
    ],
    entry_points={
        "console_scripts": [
            # Add CLI commands here if needed
        ],
    },
)
