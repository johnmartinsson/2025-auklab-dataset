import argparse
import sys
from pathlib import Path

import yaml

REPO_ROOT = next(parent for parent in Path(__file__).resolve().parents if (parent / 'src').is_dir())
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.common import artifact_path, parse_config_datetime
from src.data_loading.weather import WEATHER_MEASUREMENT_COLUMNS, load_all_weather, load_weather_hourly_averages
from src.plotting import (
    MAAD_METRIC_COLUMNS,
    MAAD_METRIC_LABELS,
    STAGED_COVERAGE_SERIES,
    count_recorded_minutes_by_hour,
    count_staged_unique_start_times_by_hour,
    load_chick_jump_symbols,
    load_ecological_event_symbols,
    load_maad_hourly_averages,
    load_microphone_ledges,
    load_microphone_ledge_stations,
    load_ecological_events,
    plot_ecological_events_heatmap,
    maad_metric_colormap,
    plot_season_wind_rose,
    plot_two_panel_maad_heatmap,
    plot_weather_hourly_average_heatmaps,
    plot_season_heatmap,
    staged_coverage_colormap,
)


VALID_AUDIO_FILES_PATH = artifact_path('file_validity.valid_audio_files')
VALID_VIDEO_FILES_PATH = artifact_path('file_validity.valid_video_files')
MAAD_ANALYSIS_PATH = artifact_path('analysis.audio_maad_soundscape')
MICROPHONE_CONFIG_PATH = REPO_ROOT / 'config/microphone_config.json'
MAIN_CONFIG_PATH = REPO_ROOT / 'config/config.yaml'
DATA_RELEASE_CONFIG_PATH = REPO_ROOT / 'config/data_release.yaml'
DEFAULT_OUTPUT_DIR = artifact_path('plots.output_dir')
JOINT_MAAD_START_DATE = '2025-07-01'
JOINT_MAAD_END_DATE = '2025-07-16'


def read_yaml(path):
    with open(path, 'r') as f:
        return yaml.safe_load(f)


def coverage_date_window(args, data_release_config, media_type):
    media_start_date = getattr(args, f'{media_type}_coverage_start_date')
    media_end_date = getattr(args, f'{media_type}_coverage_end_date')
    start_date = media_start_date or args.coverage_start_date or data_release_config['main_data'][media_type]['start_date']
    end_date = media_end_date or args.coverage_end_date or data_release_config['main_data'][media_type]['end_date']
    return (
        parse_config_datetime(start_date),
        parse_config_datetime(end_date, is_end=True),
    )


def produce_plot(manifest_path, media_type, output_path, start_time=None, end_time=None):
    hourly_counts_df, season_start, season_end, skipped_files = count_recorded_minutes_by_hour(
        manifest_path,
        media_type,
        start_time=start_time,
        end_time=end_time,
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


def produce_staged_coverage_plots(
    staged_files_dir,
    output_dir,
    plot_ecological_events=True,
    start_time=None,
    end_time=None,
):
    hourly_counts_by_series, skipped_files = count_staged_unique_start_times_by_hour(
        staged_files_dir,
        start_time=start_time,
        end_time=end_time,
    )
    events_path = ecological_events_path(staged_files_dir) if plot_ecological_events else None
    coverage_cmap, coverage_norm, coverage_ticks = staged_coverage_colormap()
    season_start = min(series_data[1] for series_data in hourly_counts_by_series.values())
    season_end = max(series_data[2] for series_data in hourly_counts_by_series.values())

    for series_key, (hourly_counts_df, series_start, series_end) in hourly_counts_by_series.items():
        hourly_symbols_df = None
        if events_path:
            hourly_symbols_df = load_ecological_event_symbols(events_path, series_start, series_end)

        output_path = output_dir / 'staged_coverage' / f'{series_key}.png'
        plot_season_heatmap(
            hourly_counts_df=hourly_counts_df,
            season_start=series_start,
            season_end=series_end,
            output_path=output_path,
            hourly_symbols_df=hourly_symbols_df,
            cmap=coverage_cmap,
            norm=coverage_norm,
            colorbar_ticks=coverage_ticks,
            show_symbol_legend=False,
            title=STAGED_COVERAGE_SERIES[series_key]['title'],
            colorbar_label='Unique file start times per hour',
        )
        print(f'Wrote {output_path}')

    if skipped_files:
        print(f'Staged coverage skipped files without parseable timestamps: {len(skipped_files)}')

    if events_path:
        ecological_events_df = load_ecological_events(events_path, season_start, season_end)
        output_path = output_dir / 'ecological_events' / 'hour_by_season_day.png'
        plot_ecological_events_heatmap(
            ecological_events_df,
            season_start,
            season_end,
            output_path,
        )
        print(f'Wrote {output_path}')


def staged_weather_dir(staged_files_dir):
    return staged_files_dir / 'main_data' / 'data' / 'weather'


def produce_weather_plots(weather_dir, start_time, end_time, output_dir, raw_weather_dir=None):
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
    if raw_weather_dir is not None:
        raw_weather_df = load_all_weather(raw_weather_dir)
        raw_weather_df = raw_weather_df[
            (raw_weather_df['timestamp'] >= start_time)
            & (raw_weather_df['timestamp'] <= end_time)
        ]
        wind_rose_path = output_dir / 'weather' / 'wind_rose.png'
        plot_season_wind_rose(raw_weather_df, wind_rose_path)
        output_paths.append(wind_rose_path)
    else:
        print('Skipped wind rose: provide --weather-dir or --staged-files-dir')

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
    parser.add_argument('--coverage-start-date', help='Start date/time for valid audio/video coverage plots.')
    parser.add_argument('--coverage-end-date', help='End date/time for valid audio/video coverage plots.')
    parser.add_argument('--audio-coverage-start-date', help='Start date/time for valid audio coverage plots.')
    parser.add_argument('--audio-coverage-end-date', help='End date/time for valid audio coverage plots.')
    parser.add_argument('--video-coverage-start-date', help='Start date/time for valid video coverage plots.')
    parser.add_argument('--video-coverage-end-date', help='End date/time for valid video coverage plots.')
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
            coverage_start_time, coverage_end_time = coverage_date_window(args, data_release_config, media_type)
            hourly_counts_df, skipped_files = produce_plot(
                manifest_path,
                media_type,
                output_path,
                start_time=coverage_start_time,
                end_time=coverage_end_time,
            )
            total_recorded_minutes = int(hourly_counts_df['count'].sum())
            print(f'Wrote {output_path}')
            print(f'{media_type.title()} recorded minutes: {total_recorded_minutes}')
            if skipped_files:
                print(f'{media_type.title()} skipped files without parseable timestamps: {len(skipped_files)}')

    if not args.no_weather:
        staged_raw_weather_dir = staged_weather_dir(args.staged_files_dir) if args.staged_files_dir else None
        weather_dir = args.weather_dir or staged_raw_weather_dir or Path(main_config['weather']['weather_root'])
        raw_weather_dir = args.weather_dir or staged_raw_weather_dir
        weather_start_date = args.weather_start_date or data_release_config['main_data']['weather']['start_date']
        weather_end_date = args.weather_end_date or data_release_config['main_data']['weather']['end_date']
        weather_start_time = parse_config_datetime(weather_start_date)
        weather_end_time = parse_config_datetime(weather_end_date, is_end=True)
        weather_hourly_df = produce_weather_plots(
            weather_dir,
            weather_start_time,
            weather_end_time,
            args.output_dir,
            raw_weather_dir=raw_weather_dir,
        )
        print(f'Weather hourly measurements: {len(weather_hourly_df)}')

    if not args.skip_maad:
        ledges_by_channel = load_microphone_ledges(args.microphone_config)
        channels_by_ledge = {ledge: channel for channel, ledge in ledges_by_channel.items()}
        stations_by_ledge = load_microphone_ledge_stations(args.microphone_config)
        maad_events_path = ecological_events_path(args.staged_files_dir) if args.staged_files_dir and not args.no_ecological_events else None
        maad_hourly_df, season_start, season_end = load_maad_hourly_averages(args.maad_analysis)
        joint_start = parse_config_datetime(JOINT_MAAD_START_DATE)
        joint_end = parse_config_datetime(JOINT_MAAD_END_DATE, is_end=True)

        for metric_column in MAAD_METRIC_COLUMNS:
            for channel, ledge in ledges_by_channel.items():
                channel_df = maad_hourly_df[maad_hourly_df['channel'] == channel][['date', 'hour', metric_column]]
                channel_df = channel_df.rename(columns={metric_column: 'count'})
                chick_jump_symbols_df = None
                if maad_events_path:
                    chick_jump_symbols_df = load_chick_jump_symbols(
                        maad_events_path,
                        stations_by_ledge[ledge],
                        season_start,
                        season_end,
                    )
                output_path = args.output_dir / 'maad' / metric_column / f'{ledge}.png'
                plot_season_heatmap(
                    hourly_counts_df=channel_df,
                    season_start=season_start,
                    season_end=season_end,
                    output_path=output_path,
                    hourly_symbols_df=chick_jump_symbols_df,
                    show_symbol_legend=False,
                    cmap=maad_metric_colormap(metric_column),
                    title=f'{ledge} {metric_column}',
                    colorbar_label=MAAD_METRIC_LABELS.get(metric_column, f'Mean {metric_column}'),
                )
                print(f'Wrote {output_path}')

            chick_jump_symbols_by_ledge = {}
            if maad_events_path:
                for ledge in ['TRI7C', 'ROST2']:
                    chick_jump_symbols_by_ledge[ledge] = load_chick_jump_symbols(
                        maad_events_path,
                        stations_by_ledge[ledge],
                        joint_start,
                        joint_end,
                    )
            output_path = args.output_dir / 'maad_joint' / f'{metric_column}_TRI7C_ROST2.png'
            plot_two_panel_maad_heatmap(
                maad_hourly_df=maad_hourly_df,
                ledge_channels=channels_by_ledge,
                metric_column=metric_column,
                season_start=joint_start,
                season_end=joint_end,
                output_path=output_path,
                chick_jump_symbols_by_ledge=chick_jump_symbols_by_ledge,
            )
            print(f'Wrote {output_path}')

    if args.staged_files_dir:
        staged_start_date = args.coverage_start_date or data_release_config['main_data']['audio']['start_date']
        staged_end_date = args.coverage_end_date or data_release_config['main_data']['audio']['end_date']
        produce_staged_coverage_plots(
            args.staged_files_dir,
            args.output_dir,
            plot_ecological_events=not args.no_ecological_events,
            start_time=parse_config_datetime(staged_start_date),
            end_time=parse_config_datetime(staged_end_date, is_end=True),
        )


if __name__ == '__main__':
    main()