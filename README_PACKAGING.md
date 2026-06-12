# Packaging Notes

These notes describe the current release preparation workflow for maintainers.

The goal is to produce two standalone release directories:

- `main_data/`: primary SND deposit.
- `complementary_data/`: complementary Zenodo deposit.

Large source files and staged release outputs are not tracked in Git.

## Set Up The Environment

Use the Anaconda environment file, then install the repository in editable mode:

```bash
conda env create -f environment.yml
conda activate auklab-2025
pip install -e .
```

The video validation, audio compression, and OPUS audio loading steps also require `ffmpeg` and `ffprobe` on the system path.

## Inputs

Input locations are configured in:

- `config/config.yaml`
- `config/data_release.yaml`
- `config/camera_config.json`
- `config/microphone_config.json`

The expected local inputs are:

- raw audio files
- raw video files
- WeatherLink SQLite databases
- ecological metadata database
- compressed main-data audio files, when packaging the final release

## Validate Source Files

Run the source-file validation scripts before building release manifests:

```bash
python scripts/file_validity/audio/check_audio_file_validity.py
python scripts/file_validity/video/check_video_file_validity.py
python scripts/file_validity/weather/check_weather_file_validity.py
```

These scripts write generated file lists under `artefacts/file_validity/`.

## Build Manifests

Build the main-data and complementary-data manifests:

```bash
python scripts/data_release/build_main_data_manifest.py --compressed-audio
python scripts/data_release/build_complementary_data_manifest.py
```

Generated release manifests are written under `artefacts/release_manifests/`.

## Export Staged Data

For a real export:

```bash
python scripts/data_release/export_data.py /path/to/staged_release --real
```

For a dry run with empty placeholder files:

```bash
python scripts/data_release/export_data.py /path/to/staged_release
```

The export step creates:

- `main_data/`
- `complementary_data/`
- per-release `metadata/` directories
- selected-file CSVs
- copied config files
- ecological events CSV
- checksums CSV

## Package Archives

Package a staged export into zip archives:

```bash
python scripts/data_release/package_data.py /path/to/staged_release --output-dir /path/to/archives --archive-size-gb 2.5
```

Or run the combined helper:

```bash
python scripts/data_release/build_final_release.py \
  --stage-files-output-dir /path/to/staged_release \
  --archive-output-dir /path/to/archives \
  --archive-size-gb 2.5 \
  --real
```

The packaging contract is still being finalized. The next intended step is to make metadata a separate first archive and add an extraction script that verifies archive and file checksums.

## Final Checks Before Upload

Before uploading, check that:

- source-file validation has been rerun for the final source roots
- release manifests match the intended date ranges and file counts
- staged metadata contains no machine-specific paths in public-facing files
- checksums were generated after the final export
- archive checksums were generated after final packaging
- README, citation, license, DOI, and contact placeholders have been updated