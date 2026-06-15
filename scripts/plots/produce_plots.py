import argparse
import sys
from pathlib import Path

import yaml

REPO_ROOT = next(parent for parent in Path(__file__).resolve().parents if (parent / 'src').is_dir())
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.common import artifact_path, parse_config_datetime
from src.data_loading.weather import WEATHER_MEASUREMENT_COLUMNS, load_weather_hourly_averages
from src.plotting import (
    MAAD_METRIC_COLUMNS,
    MAAD_METRIC_LABELS,
    STAGED_COVERAGE_SERIES,
    count_recorded_minutes_by_hour,
    count_staged_unique_start_times_by_hour,
    load_ecological_event_symbols,
    load_maad_hourly_averages,
    load_microphone_ledges,
    maad_metric_colormap,
    plot_weather_hourly_average_heatmaps,
    plot_season_heatmap,
)


VALID_AUDIO_FILES_PATH = artifact_path('file_validity.valid_audio_files')
VALID_VIDEO_FILES_PATH = artifact_path('file_validity.valid_video_files')
MAAD_ANALYSIS_PATH = artifact_path('analysis.audio_maad_soundscape')
MICROPHONE_CONFIG_PATH = REPO_ROOT / 'config/microphone_config.json'
MAIN_CONFIG_PATH = REPO_ROOT / 'config/config.yaml'
DATA_RELEASE_CONFIG_PATH = REPO_ROOT / 'config/data_release.yaml'
DEFAULT_OUTPUT_DIR = artifact_path('plots.output_dir')


def read_yaml(path):
    with open(path, 'r') as f:
        return yaml.safe_load(f)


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
        title=f'Valid {media_type} coverage',
        colorbar_label='Recorded minutes per hour',
    )

    return hourly_counts_df, skipped_files


def ecological_events_path(staged_files_dir):
    path = staged_files_dir / 'main_data' / 'metadata' / 'ecological_events.csv'
    if path.exists():
        return path

    path = staged_files_dir / 'complementary_data' / 'metadata' / 'ecological_events.csv'
    if path.exists():
        return path

    return None


def produce_staged_coverage_plots(staged_files_dir, output_dir, plot_ecological_events=True):
    hourly_counts_by_series, skipped_files = count_staged_unique_start_times_by_hour(staged_files_dir)
    events_path = ecological_events_path(staged_files_dir) if plot_ecological_events else None

    for series_key, (hourly_counts_df, season_start, season_end) in hourly_counts_by_series.items():
        hourly_symbols_df = None
        if events_path:
            hourly_symbols_df = load_ecological_event_symbols(events_path, season_start, season_end)

        output_path = output_dir / 'staged_coverage' / f'{series_key}.png'
        plot_season_heatmap(
            hourly_counts_df=hourly_counts_df,
            season_start=season_start,
            season_end=season_end,
            output_path=output_path,
            hourly_symbols_df=hourly_symbols_df,
            cmap='Greens',
            title=STAGED_COVERAGE_SERIES[series_key]['title'],
            colorbar_label='Unique file start times per hour',
        )
        print(f'Wrote {output_path}')

    if skipped_files:
        print(f'Staged coverage skipped files without parseable timestamps: {len(skipped_files)}')


def produce_weather_plots(weather_dir, start_time, end_time, output_dir):
    hourly_weather_df, season_start, season_end = load_weather_hourly_averages(
        weather_dir,
        start_time=start_time,
        end_time=end_time,
        measurement_columns=WEATHER_MEASUREMENT_COLUMNS,
    )
    output_paths = plot_weather_hourly_average_heatmaps(
        hourly_weather_df,
        season_start,
        season_end,
        output_dir / 'weather',
        measurement_columns=WEATHER_MEASUREMENT_COLUMNS,
    )

    for output_path in output_paths:
        print(f'Wrote {output_path}')

    return hourly_weather_df


def main():
    parser = argparse.ArgumentParser(description='Produce hourly recorded-minute heatmaps for valid audio and video files.')
    parser.add_argument('--audio-manifest', default=VALID_AUDIO_FILES_PATH, type=Path)
    parser.add_argument('--video-manifest', default=VALID_VIDEO_FILES_PATH, type=Path)
    parser.add_argument('--maad-analysis', default=MAAD_ANALYSIS_PATH, type=Path)
    parser.add_argument('--microphone-config', default=MICROPHONE_CONFIG_PATH, type=Path)
    parser.add_argument('--weather-dir', type=Path)
    parser.add_argument('--weather-start-date')
    parser.add_argument('--weather-end-date')
    parser.add_argument('--skip-audio-video', action='store_true')
    parser.add_argument('--skip-maad', action='store_true')
    parser.add_argument('--no-weather', action='store_true')
    parser.add_argument('--staged-files-dir', type=Path)
    parser.add_argument('--no-ecological-events', action='store_true')
    parser.add_argument('--output-dir', default=DEFAULT_OUTPUT_DIR, type=Path)
    args = parser.parse_args()

    args.output_dir.mkdir(parents=True, exist_ok=True)
    main_config = read_yaml(MAIN_CONFIG_PATH)
    data_release_config = read_yaml(DATA_RELEASE_CONFIG_PATH)

    plot_specs = [
        ('audio', args.audio_manifest, args.output_dir / 'valid_audio_hourly_counts_heatmap.png'),
        ('video', args.video_manifest, args.output_dir / 'valid_video_hourly_counts_heatmap.png'),
    ]

    if not args.skip_audio_video:
        for media_type, manifest_path, output_path in plot_specs:
            hourly_counts_df, skipped_files = produce_plot(manifest_path, media_type, output_path)
            total_recorded_minutes = int(hourly_counts_df['count'].sum())
            print(f'Wrote {output_path}')
            print(f'{media_type.title()} recorded minutes: {total_recorded_minutes}')
            if skipped_files:
                print(f'{media_type.title()} skipped files without parseable timestamps: {len(skipped_files)}')

    if not args.no_weather:
        weather_dir = args.weather_dir or Path(main_config['weather']['weather_root'])
        weather_start_date = args.weather_start_date or data_release_config['main_data']['weather']['start_date']
        weather_end_date = args.weather_end_date or data_release_config['main_data']['weather']['end_date']
        weather_start_time = parse_config_datetime(weather_start_date)
        weather_end_time = parse_config_datetime(weather_end_date, is_end=True)
        weather_hourly_df = produce_weather_plots(
            weather_dir,
            weather_start_time,
            weather_end_time,
            args.output_dir,
        )
        print(f'Weather hourly measurements: {len(weather_hourly_df)}')

    if not args.skip_maad:
        ledges_by_channel = load_microphone_ledges(args.microphone_config)
        maad_hourly_df, season_start, season_end = load_maad_hourly_averages(args.maad_analysis)

        for metric_column in MAAD_METRIC_COLUMNS:
            for channel, ledge in ledges_by_channel.items():
                channel_df = maad_hourly_df[maad_hourly_df['channel'] == channel][['date', 'hour', metric_column]]
                channel_df = channel_df.rename(columns={metric_column: 'count'})
                output_path = args.output_dir / 'maad' / metric_column / f'{ledge}.png'
                plot_season_heatmap(
                    hourly_counts_df=channel_df,
                    season_start=season_start,
                    season_end=season_end,
                    output_path=output_path,
                    cmap=maad_metric_colormap(metric_column),
                    title=f'{ledge} {metric_column}',
                    colorbar_label=MAAD_METRIC_LABELS.get(metric_column, f'Mean {metric_column}'),
                )
                print(f'Wrote {output_path}')

    if args.staged_files_dir:
        produce_staged_coverage_plots(
            args.staged_files_dir,
            args.output_dir,
            plot_ecological_events=not args.no_ecological_events,
        )


if __name__ == '__main__':
    main()