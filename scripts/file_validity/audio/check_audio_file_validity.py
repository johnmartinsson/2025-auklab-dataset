import os
import sys
from pathlib import Path
import argparse
import json
import shutil
import subprocess
import yaml
import soundfile as sf
import tqdm

REPO_ROOT = next(parent for parent in Path(__file__).resolve().parents if (parent / 'src').is_dir())
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.common import artifact_path, filter_files_by_time_window, load_line_list, media_file_start_time, parse_config_datetime

VALID_AUDIO_FILES_PATH = artifact_path('file_validity.valid_audio_files')
INVALID_AUDIO_FILES_PATH = artifact_path('file_validity.invalid_audio_files')
COMPRESSED_AUDIO_FILES_PATH = artifact_path('file_validity.compressed_audio_files')
VALID_COMPRESSED_AUDIO_FILES_PATH = artifact_path('file_validity.valid_compressed_audio_files')
INVALID_COMPRESSED_AUDIO_FILES_PATH = artifact_path('file_validity.invalid_compressed_audio_files')
DATA_RELEASE_CONFIG_PATH = REPO_ROOT / 'config/data_release.yaml'
MAIN_CONFIG_PATH = REPO_ROOT / 'config/config.yaml'
COMPRESSED_DURATION_TOLERANCE_SECONDS = 5

def expected_subtype(config):
    bit_depth = config['bit_depth']
    if bit_depth == 32:
        return 'FLOAT'
    return f"PCM_{bit_depth}"

def expected_duration_by_prefix(config):
    bytes_per_second = config['n_channels'] * config['sample_rate'] * config['bit_depth'] / 8
    return {
        prefix: round(size / bytes_per_second)
        for prefix, size in config['prefix_and_size']
    }

def duration_for_file_name(file_path, config):
    file_name = os.path.basename(file_path)
    for prefix, duration_seconds in expected_duration_by_prefix(config).items():
        if file_name.startswith(prefix):
            return duration_seconds
    return None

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

def check_original_audio_properties(file_path, config):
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
    except Exception as exc:
        return False, f"error reading audio file: {exc}"

def check_original_audio_file_validity(file_path, config):
    reasons = []
    valid_prefix_and_size, prefix_and_size_reason = check_valid_prefix_and_size(file_path, config)
    valid_audio_properties, audio_properties_reason = check_original_audio_properties(file_path, config)

    if not valid_prefix_and_size:
        reasons.append(prefix_and_size_reason)
    if not valid_audio_properties:
        reasons.append(audio_properties_reason)

    return {
        'valid': len(reasons) == 0,
        'reasons': reasons,
    }

def get_compressed_audio_metadata(file_path):
    if shutil.which('ffprobe') is None:
        return None, 'ffprobe not found'

    command = [
        'ffprobe',
        '-v', 'error',
        '-select_streams', 'a:0',
        '-show_entries', 'stream=codec_name,sample_rate,channels,duration:format=duration',
        '-of', 'json',
        file_path,
    ]

    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=10, check=False)
    except subprocess.TimeoutExpired:
        return None, 'ffprobe timed out'

    if result.returncode != 0:
        error = result.stderr.strip() or 'ffprobe failed'
        return None, error

    try:
        metadata = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        return None, f'could not parse ffprobe output: {exc}'

    streams = metadata.get('streams', [])
    if not streams:
        return None, 'no audio stream found'

    return {
        'stream': streams[0],
        'format': metadata.get('format', {}),
    }, None

def expected_compressed_codec(compression_config):
    codec = compression_config['codec']
    if codec == 'libopus':
        return 'opus'
    return codec

def check_compressed_audio_properties(file_path, audio_config, compression_config):
    metadata, error = get_compressed_audio_metadata(file_path)
    if error:
        return False, f'error reading compressed audio file: {error}'

    stream = metadata['stream']
    format_info = metadata['format']
    expected_codec = expected_compressed_codec(compression_config)

    if stream.get('codec_name') != expected_codec:
        return False, f"invalid codec: expected {expected_codec}, got {stream.get('codec_name')}"
    if int(stream.get('channels', 0)) != audio_config['n_channels']:
        return False, f"invalid number of channels: expected {audio_config['n_channels']}, got {stream.get('channels')}"
    if int(stream.get('sample_rate', 0)) != audio_config['sample_rate']:
        return False, f"invalid sample rate: expected {audio_config['sample_rate']} Hz, got {stream.get('sample_rate')} Hz"

    expected_duration = duration_for_file_name(file_path, audio_config)
    if expected_duration is None:
        return False, 'invalid prefix: could not determine expected duration'

    duration = stream.get('duration') or format_info.get('duration')
    try:
        duration = float(duration)
    except (TypeError, ValueError):
        return False, 'invalid duration: could not read duration'

    duration_difference = abs(duration - expected_duration)
    if duration_difference > COMPRESSED_DURATION_TOLERANCE_SECONDS:
        return False, (
            f"invalid duration: expected {expected_duration} +/- {COMPRESSED_DURATION_TOLERANCE_SECONDS} seconds, "
            f"got {duration:.3f} seconds, difference {duration_difference:.3f} seconds"
        )

    return True, None

def valid_source_stems():
    return {Path(file_path).stem for file_path in load_line_list(VALID_AUDIO_FILES_PATH)}

def check_compressed_audio_file_validity(file_path, audio_config, compression_config, source_stems):
    reasons = []

    if not os.path.exists(file_path):
        reasons.append('file does not exist')
    elif os.path.getsize(file_path) == 0:
        reasons.append('file is empty')

    expected_extension = compression_config['extension'].lower()
    if not file_path.lower().endswith(expected_extension):
        reasons.append(f"invalid extension: expected {expected_extension}")

    if Path(file_path).stem not in source_stems:
        reasons.append('invalid source: no matching valid raw audio file')

    if not reasons:
        valid_properties, properties_reason = check_compressed_audio_properties(file_path, audio_config, compression_config)
        if not valid_properties:
            reasons.append(properties_reason)

    return {
        'valid': len(reasons) == 0,
        'reasons': reasons,
    }

def write_results(valid_files, invalid_files, valid_path, invalid_path):
    valid_path.parent.mkdir(parents=True, exist_ok=True)
    with open(valid_path, 'w') as f:
        for file_path in valid_files:
            f.write(file_path + '\n')

    invalid_path.parent.mkdir(parents=True, exist_ok=True)
    with open(invalid_path, 'w') as f:
        for file_path, reasons in invalid_files:
            f.write(file_path + ' | ' + '; '.join(reasons) + '\n')

def load_config():
    with open(MAIN_CONFIG_PATH, 'r') as f:
        main_config = yaml.safe_load(f)
    with open(DATA_RELEASE_CONFIG_PATH, 'r') as f:
        release_config = yaml.safe_load(f)
    return main_config, release_config

def parse_date_window(args):
    start_time = parse_config_datetime(args.start_date) if args.start_date else None
    end_time = parse_config_datetime(args.end_date, is_end=True) if args.end_date else None
    return start_time, end_time


def date_filter_enabled(start_time, end_time):
    return start_time is not None or end_time is not None


def should_check_audio_file(file_path, start_time, end_time):
    if not date_filter_enabled(start_time, end_time):
        return True, None

    file_start_time = media_file_start_time(file_path, 'audio')
    if file_start_time is None:
        return False, 'no timestamp'
    if start_time is not None and file_start_time < start_time:
        return False, 'outside date window'
    if end_time is not None and file_start_time > end_time:
        return False, 'outside date window'
    return True, None


def print_skipped_counts(skipped_without_timestamp, skipped_outside_window):
    if skipped_without_timestamp:
        print(f"Skipped files without parseable timestamps: {skipped_without_timestamp}")
    if skipped_outside_window:
        print(f"Skipped files outside date window: {skipped_outside_window}")


def check_original_audio_files(audio_config, start_time=None, end_time=None):
    audio_root = audio_config['audio_root']
    print(f"Audio root directory: {audio_root}")
    if date_filter_enabled(start_time, end_time):
        print(f"Date window: {start_time} to {end_time}")

    valid_files = []
    invalid_files = []
    skipped_without_timestamp = 0
    skipped_outside_window = 0

    for root, dirs, files in os.walk(audio_root):
        for file_name in tqdm.tqdm(files, desc=f"Processing files in {root}"):
            file_path = os.path.join(root, file_name)
            should_check, skip_reason = should_check_audio_file(file_path, start_time, end_time)
            if not should_check:
                if skip_reason == 'no timestamp':
                    skipped_without_timestamp += 1
                else:
                    skipped_outside_window += 1
                continue

            result = check_original_audio_file_validity(file_path, audio_config)
            if result['valid']:
                valid_files.append(file_path)
            else:
                invalid_files.append((file_path, result['reasons']))

    write_results(valid_files, invalid_files, VALID_AUDIO_FILES_PATH, INVALID_AUDIO_FILES_PATH)

    print(f"Valid files: {len(valid_files)}")
    print(f"Invalid files: {len(invalid_files)}")
    print_skipped_counts(skipped_without_timestamp, skipped_outside_window)
    print(f"Wrote {VALID_AUDIO_FILES_PATH} and {INVALID_AUDIO_FILES_PATH}")

def check_compressed_audio_files(audio_config, compression_config, start_time=None, end_time=None):
    compressed_files = load_line_list(COMPRESSED_AUDIO_FILES_PATH)
    skipped_without_timestamp = []
    skipped_outside_window = []
    if date_filter_enabled(start_time, end_time):
        print(f"Date window: {start_time} to {end_time}")
        compressed_files, skipped_without_timestamp, skipped_outside_window = filter_files_by_time_window(
            compressed_files,
            'audio',
            start_time=start_time,
            end_time=end_time,
        )

    source_stems = valid_source_stems()
    valid_files = []
    invalid_files = []

    for file_path in tqdm.tqdm(compressed_files, desc='Processing compressed audio files'):
        result = check_compressed_audio_file_validity(file_path, audio_config, compression_config, source_stems)
        if result['valid']:
            valid_files.append(file_path)
        else:
            invalid_files.append((file_path, result['reasons']))

    write_results(valid_files, invalid_files, VALID_COMPRESSED_AUDIO_FILES_PATH, INVALID_COMPRESSED_AUDIO_FILES_PATH)

    print(f"Compressed files: {len(compressed_files)}")
    print(f"Valid compressed files: {len(valid_files)}")
    print(f"Invalid compressed files: {len(invalid_files)}")
    print_skipped_counts(len(skipped_without_timestamp), len(skipped_outside_window))
    print(f"Wrote {VALID_COMPRESSED_AUDIO_FILES_PATH} and {INVALID_COMPRESSED_AUDIO_FILES_PATH}")

def main():
    parser = argparse.ArgumentParser(description='Check audio file validity.')
    parser.add_argument('--mode', choices=['original', 'compressed'], default='original')
    parser.add_argument('--start-date', help='Only validate files whose rounded start time is on or after this date/time.')
    parser.add_argument('--end-date', help='Only validate files whose rounded start time is on or before this date/time.')
    args = parser.parse_args()

    main_config, release_config = load_config()
    audio_config = main_config['audio']
    compression_config = release_config['main_data']['audio']['compression']
    start_time, end_time = parse_date_window(args)

    if args.mode == 'original':
        check_original_audio_files(audio_config, start_time, end_time)
    else:
        check_compressed_audio_files(audio_config, compression_config, start_time, end_time)

if __name__ == "__main__":
    main()