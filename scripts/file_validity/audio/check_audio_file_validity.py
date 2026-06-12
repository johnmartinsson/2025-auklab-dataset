import os
import sys
from pathlib import Path

import yaml
import soundfile as sf
import tqdm

REPO_ROOT = next(parent for parent in Path(__file__).resolve().parents if (parent / 'src').is_dir())
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.common import artifact_path


VALID_AUDIO_FILES_PATH = artifact_path('file_validity.valid_audio_files')
INVALID_AUDIO_FILES_PATH = artifact_path('file_validity.invalid_audio_files')

def expected_subtype(config):
    bit_depth = config['bit_depth']
    if bit_depth == 32:
        return 'FLOAT'
    return f"PCM_{bit_depth}"


def check_valid_prefix_and_size(file_path, config):
    file_name = os.path.basename(file_path)
    file_size = os.path.getsize(file_path)
    valid_prefixes = []

    for prefix, size in config['prefix_and_size']:
        valid_prefixes.append(prefix)
        if file_name.startswith(prefix):
            size_difference = abs(file_size - size)
            if size_difference > config['size_tolerance_bytes']:
                return False, (
                    f"invalid size for prefix {prefix}: expected {size} +/- {config['size_tolerance_bytes']} bytes, "
                    f"got {file_size} bytes, difference {size_difference} bytes"
                )
            return True, None

    return False, f"invalid prefix, expected one of: {', '.join(valid_prefixes)}"


def check_audio_file_properties(file_path, config):
    try:
        info = sf.info(file_path)
        if info.channels != config['n_channels']:
            return False, f"invalid number of channels: expected {config['n_channels']}, got {info.channels}"
        if info.samplerate != config['sample_rate']:
            return False, f"invalid sample rate: expected {config['sample_rate']} Hz, got {info.samplerate} Hz"
        expected_audio_subtype = expected_subtype(config)
        if info.subtype != expected_audio_subtype:
            return False, f"invalid bit depth/subtype: expected {expected_audio_subtype}, got {info.subtype}"
        return True, None
    except Exception as e:
        return False, f"error reading audio file: {str(e)}"
    

def check_audio_file_validity(file_path, config):
    reasons = []
    valid_prefix_and_size, prefix_and_size_reason = check_valid_prefix_and_size(file_path, config)
    valid_audio_properties, audio_properties_reason = check_audio_file_properties(file_path, config)

    if not valid_prefix_and_size:
        reasons.append(prefix_and_size_reason)

    if not valid_audio_properties:
        reasons.append(audio_properties_reason)

    return {
        'valid': len(reasons) == 0,
        'reasons': reasons,
    }


def write_results(valid_files, invalid_files):
    VALID_AUDIO_FILES_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(VALID_AUDIO_FILES_PATH, 'w') as f:
        for file_path in valid_files:
            f.write(file_path + '\n')

    INVALID_AUDIO_FILES_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(INVALID_AUDIO_FILES_PATH, 'w') as f:
        for file_path, reasons in invalid_files:
            f.write(file_path + ' | ' + '; '.join(reasons) + '\n')

def main():
    # load config audio_root
    with open('config/config.yaml', 'r') as f:
        config = yaml.safe_load(f)
        audio_config = config['audio']
        audio_root = audio_config['audio_root']

    print(f"Audio root directory: {audio_root}")

    valid_files = []
    invalid_files = []

    # loop through audio files in audio_root and check if they are valid
    for root, dirs, files in os.walk(audio_root):
        for file in tqdm.tqdm(files, desc=f"Processing files in {root}"):
            file_path = os.path.join(root, file)
            result = check_audio_file_validity(file_path, audio_config)
            if result['valid']:
                valid_files.append(file_path)
            else:
                invalid_files.append((file_path, result['reasons']))

    write_results(valid_files, invalid_files)

    print(f"Valid files: {len(valid_files)}")
    print(f"Invalid files: {len(invalid_files)}")
    print(f"Wrote {VALID_AUDIO_FILES_PATH} and {INVALID_AUDIO_FILES_PATH}")


if __name__ == "__main__":
    main()