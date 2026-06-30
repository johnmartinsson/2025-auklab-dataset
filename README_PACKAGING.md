# Packaging Notes

These notes describe the current release preparation workflow for maintainers.

The goal is to produce one SND release directory:

- `2025_auklab_dataset/`: compressed audio, event-focused uncompressed audio, selected video, and weather data.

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
- compressed audio files, when packaging the final release

## Validate Source Files

Run the source-file validation scripts before building release manifests:

```bash
python scripts/file_validity/audio/check_audio_file_validity.py
python scripts/file_validity/video/check_video_file_validity.py
python scripts/file_validity/weather/check_weather_file_validity.py
```

These scripts write generated file lists under `artefacts/file_validity/`.

## Build Manifests

Build the data release manifests:

```bash
python scripts/data_release/build_data_manifest.py --compressed-audio
```

Generated release manifests are written under `artefacts/release_manifests/` as `compressed_audio_manifest.csv`, `uncompressed_audio_manifest.csv`, `video_manifest.csv`, and `weather_manifest.csv`.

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

- `2025_auklab_dataset/`
- `data/compressed_audio/`, `data/uncompressed_audio/`, `data/video/`, and `data/weather/`
- a `metadata/` directory
- release-root `README.md` files
- release-root extraction scripts
- `metadata/files.csv`
- `metadata/provenance.yaml`
- `metadata/validation_summary.csv`
- internal selected-file CSVs under `artefacts/release_provenence/`
- copied config files
- ecological events CSV
- `metadata/SHA256SUMS.txt` with release-tree checksums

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

The archive output directory contains:

- `README.md`: first-step extraction instructions for users.
- `archives.csv`: structured archive manifest with archive sizes, SHA-256 checksums, archive type, release membership, and file counts.
- `SHA256SUMS.txt`: standard SHA-256 checksum file for all zip archives, suitable for `sha256sum -c SHA256SUMS.txt`.
- `2025_auklab_dataset_metadata.zip`: release README, metadata, and extraction script.
- `2025_auklab_dataset_part_*.zip`: data files only.

Users should extract the metadata archive first, then run the release extraction script. The extraction script verifies each data archive before extraction and verifies the files from that archive after extraction:

```bash
unzip 2025_auklab_dataset_metadata.zip
python 2025_auklab_dataset/extract_2025_auklab_dataset.py --archives-dir . --output-dir .
```

To verify downloaded data archives without extracting them:

```bash
python 2025_auklab_dataset/extract_2025_auklab_dataset.py --archives-dir . --verify-only
```

To extract one archive at a time and remove each archive only after its extracted files verify correctly:

```bash
python 2025_auklab_dataset/extract_2025_auklab_dataset.py --archives-dir . --output-dir . --verify-and-remove-in-place
```

Add `--keep-going` to continue after failed archive or extraction checks and print the failed archive names at the end.

## Final Checks Before Upload

Before uploading, check that:

- source-file validation has been rerun for the final source roots
- release manifests match the intended date ranges and file counts
- staged metadata contains no machine-specific paths in public-facing files
- checksums were generated after the final export
- archive checksums were generated after final packaging
- README, citation, license, DOI, and contact placeholders have been updated