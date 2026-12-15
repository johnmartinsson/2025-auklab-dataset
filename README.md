# 2025 AukLab Dataset Support

This repository contains:
- the scripts and configuration used to prepare the 2025 AukLab Dataset, and
- TODO!!! source code and examples to get started with working with the 2025 AukLab Dataset.
- [ ] add a download script pointing towards the SND/SLU data
- [ ] add potential subset download scripts based on archive manifests
- [ ] add a proper example of how to load and work with the data centered around some of the ecological events
- [ ] add revised event time stamps if applicable

It is a support repository, not the data release itself. The 2025 AukLab Dataset is intended to be hosted as one SND release containing compressed audio, event-focused uncompressed audio, selected video, and weather data.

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
3. Export the staged `2025_auklab_dataset/` directory.
4. Package the staged directories into archives.
5. Verify checksums and review release metadata before upload.

See [README_PACKAGING.md](README_PACKAGING.md) for maintainer notes on the current packaging workflow.

## Citation And License

Citation and license information are placeholders until the final SND record is assigned.

Use [CITATION.cff](CITATION.cff) and [LICENSE](LICENSE) as reminders to update the final metadata before publication.
