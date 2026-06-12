import argparse
import sys
from datetime import timedelta
from pathlib import Path

import pandas as pd

REPO_ROOT = next(parent for parent in Path(__file__).resolve().parents if (parent / 'src').is_dir())
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.common import artifact_path, load_line_list, round_to_nearest_minute, parse_file_start_time
from src.plotting import plot_season_heatmap


VALID_AUDIO_FILES_PATH = artifact_path('file_validity.valid_audio_files')
VALID_VIDEO_FILES_PATH = artifact_path('file_validity.valid_video_files')
DEFAULT_OUTPUT_DIR = artifact_path('plots.output_dir')

TEN_MINUTE_DURATION = timedelta(minutes=10)
FULL_HOUR_DURATION = timedelta(hours=1)


def audio_file_duration(file_path):
    file_name = Path(file_path).stem
    if file_name.startswith('auklab_zoom_f8_pro_'):
        return FULL_HOUR_DURATION
    return TEN_MINUTE_DURATION


def file_duration(file_path, media_type):
    if media_type == 'audio':
        return audio_file_duration(file_path)
    if media_type == 'video':
        return TEN_MINUTE_DURATION
    raise ValueError(f'Unknown media type: {media_type}')


def count_recorded_minutes_by_hour(manifest_path, media_type):
    hourly_counts = {}
    observed_start_times = []
    observed_end_times = []
    skipped_files = []

    for file_path in load_line_list(manifest_path):
        start_time = parse_file_start_time(file_path)
        if start_time is None:
            skipped_files.append(file_path)
            continue

        start_time = round_to_nearest_minute(start_time)
        duration = file_duration(file_path, media_type)
        minute_count = int(duration.total_seconds() // 60)

        observed_start_times.append(start_time)
        observed_end_times.append(start_time + timedelta(minutes=minute_count - 1))

        for minute_offset in range(minute_count):
            minute_time = start_time + timedelta(minutes=minute_offset)
            count_key = (minute_time.date(), minute_time.hour)
            hourly_counts[count_key] = hourly_counts.get(count_key, 0) + 1

    if not observed_start_times:
        raise ValueError(f'No parseable file start times found in {manifest_path}')

    season_start = pd.Timestamp(min(observed_start_times)).normalize()
    season_end = pd.Timestamp(max(observed_end_times)).normalize()
    days = pd.date_range(season_start, season_end, freq='D')

    hourly_counts_df = pd.DataFrame(
        [
            {
                'date': day,
                'hour': hour,
                'count': hourly_counts.get((day.date(), hour), 0),
            }
            for day in days
            for hour in range(24)
        ]
    )

    return hourly_counts_df, season_start, season_end, skipped_files


def produce_plot(manifest_path, media_type, output_path):
    hourly_counts_df, season_start, season_end, skipped_files = count_recorded_minutes_by_hour(
        manifest_path,
        media_type,
    )

    plot_season_heatmap(
        hourly_counts_df=hourly_counts_df,
        season_start=season_start,
        season_end=season_end,
        output_path=output_path,
        title=f'{media_type.title()} recorded minutes per hour',
    )

    return hourly_counts_df, skipped_files


def main():
    parser = argparse.ArgumentParser(description='Produce hourly recorded-minute heatmaps for valid audio and video files.')
    parser.add_argument('--audio-manifest', default=VALID_AUDIO_FILES_PATH, type=Path)
    parser.add_argument('--video-manifest', default=VALID_VIDEO_FILES_PATH, type=Path)
    parser.add_argument('--output-dir', default=DEFAULT_OUTPUT_DIR, type=Path)
    args = parser.parse_args()

    args.output_dir.mkdir(parents=True, exist_ok=True)

    plot_specs = [
        ('audio', args.audio_manifest, args.output_dir / 'valid_audio_hourly_counts_heatmap.png'),
        ('video', args.video_manifest, args.output_dir / 'valid_video_hourly_counts_heatmap.png'),
    ]

    for media_type, manifest_path, output_path in plot_specs:
        hourly_counts_df, skipped_files = produce_plot(manifest_path, media_type, output_path)
        total_recorded_minutes = int(hourly_counts_df['count'].sum())
        print(f'Wrote {output_path}')
        print(f'{media_type.title()} recorded minutes: {total_recorded_minutes}')
        if skipped_files:
            print(f'{media_type.title()} skipped files without parseable timestamps: {len(skipped_files)}')


if __name__ == '__main__':
    main()