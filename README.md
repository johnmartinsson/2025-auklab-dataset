# AukLab 2025 Data Release Support

This repository contains:
- the scripts and configuration used to prepare the AukLab 2025 audio-visual data release, and
- TODO!!! source code and examples to get started with working with the AukLab 2025 audio-visual dataset.

It is a support repository, not the data release itself. The full data are intended to be hosted as two related deposits:

- `main_data`: the main audio, video, and weather dataset, intended for Swedish SND.
- `complementary_data`: original WAV audio around selected ecological events, intended for Zenodo.

The two deposits are related but standalone. `main_data` contains the primary compressed audio, selected video, and weather data. `complementary_data` contains a smaller set of original audio files for event-focused use.

## Repository Layout

- `config/`: release configuration and sensor metadata.
- `scripts/file_validity/`: checks that raw audio, video, and weather files meet expected technical criteria.
- `scripts/data_release/`: builds release manifests, exports staged release directories, and packages archives.
- `scripts/analysis/`: additional audio validity and soundscape analysis scripts.
- `scripts/plots/`: plotting scripts for release inspection.
- `src/`: shared loading, analysis, plotting, and utility code.
- `artefacts/`: generated local artifacts such as manifests, validation outputs, and plots.

Most generated artifacts and all large data outputs are intentionally not tracked by Git.

## Set Up The Environment

Use the Anaconda environment file, then install the repository in editable mode:

```bash
conda env create -f environment.yml
conda activate auklab-2025
pip install -e .
```

## Release Workflow

The release preparation workflow is:

1. Validate source files.
2. Build release manifests.
3. Export staged `main_data/` and `complementary_data/` directories.
4. Package the staged directories into archives.
5. Verify checksums and review release metadata before upload.

See [README_PACKAGING.md](README_PACKAGING.md) for maintainer notes on the current packaging workflow.

## Citation And License

Citation and license information are placeholders until the final SND and Zenodo records are assigned.

Use [CITATION.cff](CITATION.cff) and [LICENSE](LICENSE) as reminders to update the final metadata before publication.
