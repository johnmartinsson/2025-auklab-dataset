from __future__ import annotations

import json
import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
from matplotlib.colors import BoundaryNorm, LinearSegmentedColormap, ListedColormap
from datetime import timedelta
from pathlib import Path

from src.common import load_line_list, media_file_start_time


TEN_MINUTE_DURATION = timedelta(minutes=10)
FULL_HOUR_DURATION = timedelta(hours=1)
MAAD_METRIC_COLUMNS = ['NDSI', 'rBA', 'antroPh', 'bioPh']
MAAD_METRIC_LABELS = {
    'NDSI': 'Mean normalized difference soundscape index',
    'rBA': 'Mean relative bioacoustic activity',
    'antroPh': 'Mean anthropophony index',
    'bioPh': 'Mean biophony index',
}
MAAD_METRIC_COLORS = {
    'NDSI': '#1b9e77',
    'rBA': '#2c7fb8',
    'antroPh': '#756bb1',
    'bioPh': '#238b45',
}
WEATHER_MEASUREMENT_LABELS = {
    'temp': 'Temperature (C)',
    'hum': 'Humidity (%)',
    'wind_speed_last': 'Wind speed (m/s)',
    'wind_dir_last': 'Wind direction (degrees)',
    'rain_rate_last': 'Rain rate (mm/h)',
    'solar_rad': 'Solar radiation',
}


def white_to_color_colormap(name, color):
    return LinearSegmentedColormap.from_list(name, ['#ffffff', color], N=256)


def maad_metric_colormap(metric_column):
    color = MAAD_METRIC_COLORS.get(metric_column, '#2c7fb8')
    return white_to_color_colormap(f'{metric_column}_white_to_color', color)


def staged_coverage_colormap():
    colors = ['#ffffff', '#dbeafe', '#93c5fd', '#60a5fa', '#34d399', '#fbbf24', '#ef4444']
    cmap = ListedColormap(colors, name='staged_coverage_0_6')
    norm = BoundaryNorm(np.arange(-0.5, 7.5, 1), cmap.N, clip=True)
    return cmap, norm, list(range(7))


EVENT_SYMBOLS = {
    'egg_laid_at_utc': ('E', 'Egg Laid'),
    'egg_hatched_at_utc': ('H', 'Egg Hatched'),
    'chick_jumped_at_utc': ('G', 'Chick Jumped'),
    'egg_lost_at_utc': ('X', 'Egg Lost'),
    'chick_lost_at_utc': ('D', 'Chick Lost'),
}
EVENT_COLORS = {
    'egg_laid_at_utc': '#0072b2',
    'egg_hatched_at_utc': '#009e73',
    'chick_jumped_at_utc': '#e69f00',
    'egg_lost_at_utc': '#d55e00',
    'chick_lost_at_utc': '#cc79a7',
}
STAGED_COVERAGE_SERIES = {
    'compressed_audio_opus': {
        'release': '2025_auklab_dataset',
        'extension': '.opus',
        'title': 'Compressed audio OPUS unique start times per hour',
    },
    'video_mkv': {
        'release': '2025_auklab_dataset',
        'extension': '.mkv',
        'title': 'Video MKV unique start times per hour',
    },
    'uncompressed_audio_wav': {
        'release': '2025_auklab_dataset',
        'extension': '.wav',
        'title': 'Uncompressed audio WAV unique start times per hour',
    },
}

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


def count_recorded_minutes_by_hour(manifest_path, media_type, start_time=None, end_time=None):
    hourly_counts = {}
    observed_minute_times = []
    skipped_files = []
    coverage_start_time = start_time
    coverage_end_time = end_time

    for file_path in load_line_list(manifest_path):
        file_start_time = media_file_start_time(file_path, media_type)
        if file_start_time is None:
            skipped_files.append(file_path)
            continue

        duration = file_duration(file_path, media_type)
        minute_count = int(duration.total_seconds() // 60)

        for minute_offset in range(minute_count):
            minute_time = file_start_time + timedelta(minutes=minute_offset)
            if coverage_start_time is not None and minute_time < coverage_start_time:
                continue
            if coverage_end_time is not None and minute_time > coverage_end_time:
                continue

            count_key = (minute_time.date(), minute_time.hour)
            hourly_counts[count_key] = hourly_counts.get(count_key, 0) + 1
            observed_minute_times.append(minute_time)

    if coverage_start_time is not None and coverage_end_time is not None:
        season_start = pd.Timestamp(coverage_start_time).normalize()
        season_end = pd.Timestamp(coverage_end_time).normalize()
    elif observed_minute_times:
        season_start = pd.Timestamp(min(observed_minute_times)).normalize()
        season_end = pd.Timestamp(max(observed_minute_times)).normalize()
    else:
        raise ValueError(f'No parseable file start times found in {manifest_path}')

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


def staged_coverage_series_key(file_path):
    path = Path(file_path)
    path_parts = set(path.parts)
    suffix = path.suffix.lower()

    for series_key, series_config in STAGED_COVERAGE_SERIES.items():
        if series_config['release'] in path_parts and suffix == series_config['extension']:
            return series_key

    return None


def staged_coverage_media_type(series_key):
    extension = STAGED_COVERAGE_SERIES[series_key]['extension']
    if extension == '.mkv':
        return 'video'
    return 'audio'


def hourly_counts_from_start_times(start_times, start_time=None, end_time=None):
    coverage_start_time = start_time
    coverage_end_time = end_time
    hourly_counts = {}
    for observed_start_time in start_times:
        if coverage_start_time is not None and observed_start_time < coverage_start_time:
            continue
        if coverage_end_time is not None and observed_start_time > coverage_end_time:
            continue

        count_key = (observed_start_time.date(), observed_start_time.hour)
        hourly_counts[count_key] = hourly_counts.get(count_key, 0) + 1

    if coverage_start_time is not None and coverage_end_time is not None:
        season_start = pd.Timestamp(coverage_start_time).normalize()
        season_end = pd.Timestamp(coverage_end_time).normalize()
    elif hourly_counts:
        counted_start_times = [
            pd.Timestamp(date) + pd.Timedelta(hours=hour)
            for date, hour in hourly_counts
        ]
        season_start = pd.Timestamp(min(counted_start_times)).normalize()
        season_end = pd.Timestamp(max(counted_start_times)).normalize()
    else:
        raise ValueError('No staged start times found in the requested coverage window')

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

    return hourly_counts_df, season_start, season_end


def count_staged_unique_start_times_by_hour(staged_dir, start_time=None, end_time=None):
    start_times_by_series = {series_key: set() for series_key in STAGED_COVERAGE_SERIES}
    skipped_files = []

    for file_path in Path(staged_dir).rglob('*'):
        if not file_path.is_file():
            continue

        series_key = staged_coverage_series_key(file_path)
        if series_key is None:
            continue

        file_start_time = media_file_start_time(file_path, staged_coverage_media_type(series_key))
        if file_start_time is None:
            skipped_files.append(file_path)
            continue

        start_times_by_series[series_key].add(file_start_time)

    hourly_counts_by_series = {}
    for series_key, start_times in start_times_by_series.items():
        if start_times:
            hourly_counts_by_series[series_key] = hourly_counts_from_start_times(
                start_times,
                start_time=start_time,
                end_time=end_time,
            )

    if not hourly_counts_by_series:
        raise ValueError(f'No staged audio or video start times found in {staged_dir}')

    return hourly_counts_by_series, skipped_files


def load_ecological_events(events_csv_path, season_start=None, season_end=None):
    events = pd.read_csv(events_csv_path)
    rows = []

    for event_column, (_, label) in EVENT_SYMBOLS.items():
        if event_column not in events.columns:
            continue

        event_times = pd.to_datetime(events[event_column], errors='coerce').dropna()
        for event_time in event_times:
            event_date = event_time.normalize()
            if season_start is not None and event_date < pd.Timestamp(season_start).normalize():
                continue
            if season_end is not None and event_date > pd.Timestamp(season_end).normalize():
                continue

            rows.append(
                {
                    'date': event_date,
                    'hour': event_time.hour,
                    'hour_of_day': event_time.hour + event_time.minute / 60 + event_time.second / 3600,
                    'event_column': event_column,
                    'event_label': label,
                    'event_time': event_time,
                }
            )

    return pd.DataFrame(
        rows,
        columns=['date', 'hour', 'hour_of_day', 'event_column', 'event_label', 'event_time'],
    ).sort_values(['event_time', 'event_column']).reset_index(drop=True)


def load_ecological_event_symbols(events_csv_path, season_start=None, season_end=None):
    events = pd.read_csv(events_csv_path)
    event_hours = set()

    for event_column in EVENT_SYMBOLS:
        if event_column not in events.columns:
            continue

        for event_time in pd.to_datetime(events[event_column], errors='coerce').dropna():
            event_date = event_time.normalize()
            if season_start is not None and event_date < pd.Timestamp(season_start).normalize():
                continue
            if season_end is not None and event_date > pd.Timestamp(season_end).normalize():
                continue

            event_hours.add((event_date, event_time.hour))

    rows = [
        {
            'date': event_date,
            'hour': hour,
            'symbol': '.',
            'label': 'Ecological event',
        }
        for event_date, hour in sorted(event_hours)
    ]
    return pd.DataFrame(rows, columns=['date', 'hour', 'symbol', 'label'])


def load_chick_jump_symbols(events_csv_path, station_name, season_start=None, season_end=None):
    events = pd.read_csv(events_csv_path)
    if 'station_name' not in events.columns or 'chick_jumped_at_utc' not in events.columns:
        return pd.DataFrame(columns=['date', 'hour', 'symbol', 'label'])

    events = events[events['station_name'] == station_name]
    jump_hours = set()
    for event_time in pd.to_datetime(events['chick_jumped_at_utc'], errors='coerce').dropna():
        event_date = event_time.normalize()
        if season_start is not None and event_date < pd.Timestamp(season_start).normalize():
            continue
        if season_end is not None and event_date > pd.Timestamp(season_end).normalize():
            continue

        jump_hours.add((event_date, event_time.hour))

    rows = [
        {
            'date': event_date,
            'hour': hour,
            'symbol': '.',
            'label': 'Chick jump',
        }
        for event_date, hour in sorted(jump_hours)
    ]

    return pd.DataFrame(rows, columns=['date', 'hour', 'symbol', 'label'])


def load_microphone_ledges(config_path):
    with open(config_path, 'r') as f:
        config = json.load(f)

    return {
        int(channel): microphone['ledge']
        for channel, microphone in config['microphones'].items()
    }


def load_microphone_ledge_stations(config_path):
    with open(config_path, 'r') as f:
        config = json.load(f)

    return {
        microphone['ledge']: microphone['station_name']
        for microphone in config['microphones'].values()
    }


def load_maad_hourly_averages(parquet_path, metric_columns=MAAD_METRIC_COLUMNS):
    columns = ['status', 'window_start_time', 'channel'] + list(metric_columns)
    dataframe = pd.read_parquet(parquet_path, columns=columns)
    dataframe = dataframe[dataframe['status'] == 'ok'].copy()
    if dataframe.empty:
        raise ValueError(f'No MAAD rows found in {parquet_path}')

    dataframe['window_start_time'] = pd.to_datetime(dataframe['window_start_time'])
    dataframe['date'] = dataframe['window_start_time'].dt.normalize()
    dataframe['hour'] = dataframe['window_start_time'].dt.hour

    hourly_df = dataframe.groupby(['channel', 'date', 'hour'], as_index=False)[list(metric_columns)].mean()

    return hourly_df, hourly_df['date'].min(), hourly_df['date'].max()


def heatmap_matrix(hourly_counts_df, season_start, season_end):
    start_dt = pd.Timestamp(season_start).normalize()
    end_dt = pd.Timestamp(season_end).normalize()
    days = list(pd.date_range(start_dt, end_dt, freq="D"))
    matrix = pd.DataFrame(np.nan, index=range(24), columns=days, dtype=float)

    for _, row in hourly_counts_df.iterrows():
        day_key = pd.Timestamp(row["date"]).normalize()
        hour = int(row["hour"])
        if day_key in matrix.columns and 0 <= hour <= 23:
            matrix.at[hour, day_key] = float(row["count"])

    return matrix, days


def normalize_matrix_0_1(matrix):
    values = matrix.to_numpy(dtype=float)
    if np.all(np.isnan(values)):
        return matrix

    min_value = np.nanmin(values)
    max_value = np.nanmax(values)
    if max_value == min_value:
        return pd.DataFrame(np.zeros_like(values), index=matrix.index, columns=matrix.columns)

    normalized_values = (values - min_value) / (max_value - min_value)
    return pd.DataFrame(normalized_values, index=matrix.index, columns=matrix.columns)


def draw_heatmap_symbols(ax, days, hourly_symbols_df):
    if hourly_symbols_df is None or hourly_symbols_df.empty:
        return

    day_index_map = {day: index for index, day in enumerate(days)}
    for _, row in hourly_symbols_df.iterrows():
        day_key = pd.Timestamp(row['date']).normalize()
        hour = int(row['hour'])
        symbol = str(row['symbol']).strip()
        if day_key not in day_index_map or not 0 <= hour <= 23 or not symbol:
            continue

        x_coord = day_index_map[day_key]
        if symbol == '.':
            ax.scatter(x_coord, hour, marker='.', s=16, color='black', zorder=4)
        else:
            ax.text(
                x=x_coord,
                y=hour,
                s=symbol,
                ha='center',
                va='center',
                fontsize=10,
                color='black',
                fontweight='bold',
                zorder=4,
            )


def plot_two_panel_maad_heatmap(
    maad_hourly_df,
    ledge_channels,
    metric_column,
    season_start,
    season_end,
    output_path,
    chick_jump_symbols_by_ledge=None,
):
    ledges = ['TRI7C', 'ROST2']
    cmap = maad_metric_colormap(metric_column)
    plot_data = []

    for ledge in ledges:
        channel = ledge_channels[ledge]
        panel_df = maad_hourly_df[
            (maad_hourly_df['channel'] == channel)
            & (maad_hourly_df['date'] >= pd.Timestamp(season_start).normalize())
            & (maad_hourly_df['date'] <= pd.Timestamp(season_end).normalize())
        ][['date', 'hour', metric_column]].rename(columns={metric_column: 'count'})
        matrix, days = heatmap_matrix(panel_df, season_start, season_end)
        plot_data.append((ledge, normalize_matrix_0_1(matrix), days))

    fig, axes = plt.subplots(1, 2, figsize=(7.2, 3.7), sharey=True)
    fig.subplots_adjust(left=0.08, right=0.86, bottom=0.24, top=0.88, wspace=0.12)

    image = None
    for ax, (ledge, matrix, days) in zip(axes, plot_data):
        image = ax.imshow(
            matrix.values,
            aspect='auto',
            origin='lower',
            cmap=cmap,
            vmin=0,
            vmax=1,
        )
        step = max(1, len(days) // 4)
        tick_positions = list(range(0, len(days), step))
        ax.set_xticks(tick_positions)
        ax.set_xticklabels([days[index].strftime('%b %d') for index in tick_positions], rotation=45, ha='right')
        ax.set_yticks(range(0, 24, 3))
        ax.set_xlabel('Date')
        ax.set_title(f'{ledge} {metric_column}')
        draw_heatmap_symbols(ax, days, (chick_jump_symbols_by_ledge or {}).get(ledge))

    axes[0].set_ylabel('Hour of day')
    colorbar_axis = fig.add_axes([0.89, 0.24, 0.02, 0.64])
    colorbar = fig.colorbar(image, cax=colorbar_axis)
    colorbar.set_label(f'Within-ledge normalized {metric_column}')
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, dpi=300, bbox_inches='tight')
    plt.close(fig)


def plot_season_heatmap(
    hourly_counts_df: pd.DataFrame,
    season_start: pd.Timestamp | str,
    season_end: pd.Timestamp | str,
    output_path: Path | str,
    hourly_symbols_df: pd.DataFrame | None = None,
    cmap: str = "RdYlGn",
    title: str = "Hourly Valid Counts",
    colorbar_label: str = "Count",
    figsize: tuple[float, float] = (7.2, 3.8),
    max_date_ticks: int = 8,
    hour_tick_step: int = 3,
    vmin: float | None = 0,
    vmax: float | None = None,
    show_symbol_legend: bool = True,
    norm=None,
    colorbar_ticks=None,
) -> None:
    """
    Plot a season hour-by-day heatmap decorated with optional text symbols.
    
    Expected columns in hourly_counts_df:
        - date: Date of the count
        - hour: 0-23
        - count: Numeric value for the heatmap
        
    Expected columns in hourly_symbols_df (optional):
        - date: Date of the event
        - hour: 0-23
        - symbol: The character to print in the cell (e.g., "*", "X")
        - label: Description of the symbol for the legend
    """
    matrix, days = heatmap_matrix(hourly_counts_df, season_start, season_end)

    # 2. Setup Plot
    fig, ax = plt.subplots(figsize=figsize)
    
    # Draw Heatmap
    cmap_object = plt.get_cmap(cmap) if isinstance(cmap, str) else cmap
    image_kwargs = {
        'aspect': 'auto',
        'origin': 'lower',
        'cmap': cmap_object,
    }
    if norm is None:
        image_kwargs['vmin'] = vmin
        image_kwargs['vmax'] = vmax if vmax is not None else matrix.max().max() if not pd.isna(matrix.max().max()) else 1
    else:
        image_kwargs['norm'] = norm

    image = ax.imshow(matrix.values, **image_kwargs)
    
    # Add Colorbar
    colorbar = fig.colorbar(image, ax=ax, pad=0.02, ticks=colorbar_ticks)
    colorbar.set_label(colorbar_label)

    # Format Axes
    step = max(1, len(days) // max_date_ticks)
    tick_positions = list(range(0, len(days), step))
    tick_labels = [days[i].strftime("%Y-%m-%d") for i in tick_positions]

    ax.set_xticks(tick_positions)
    ax.set_xticklabels(tick_labels, rotation=45, ha="right")
    ax.set_yticks(range(0, 24, hour_tick_step))
    ax.set_ylabel("Hour of day")
    ax.set_xlabel("Date")
    ax.set_title(title)

    # 3. Decorate with Symbols (if provided)
    has_legend = False
    if hourly_symbols_df is not None and not hourly_symbols_df.empty:
        day_index_map = {d: i for i, d in enumerate(days)}
        legend_map = dict(hourly_symbols_df.attrs.get('legend_labels', {})) if show_symbol_legend else {}
        
        for _, row in hourly_symbols_df.iterrows():
            symbol = str(row["symbol"]).strip()
            label = str(row.get("label", "Event")).strip()
            if show_symbol_legend and symbol not in legend_map and '+' not in symbol:
                legend_map[symbol] = label

        draw_heatmap_symbols(ax, days, hourly_symbols_df)

        # Draw custom legend for symbols
        if show_symbol_legend and legend_map:
            legend_handles = [
                Line2D(
                    [0], [0], 
                    marker=f"${sym}$", 
                    linestyle="None", 
                    color="black", 
                    markersize=10, 
                    label=lbl
                )
                for sym, lbl in legend_map.items()
            ]
            
            ax.legend(
                handles=legend_handles,
                title="Events",
                loc="upper center",
                bbox_to_anchor=(0.5, -0.30),
                ncol=len(legend_handles),
                frameon=True,
            )
            has_legend = True

    # 4. Save and close
    fig.tight_layout(rect=(0, 0.24, 1, 1) if has_legend else None)
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, dpi=150, bbox_inches="tight")
    plt.close(fig)


def plot_ecological_events_heatmap(
    events_df: pd.DataFrame,
    season_start: pd.Timestamp | str,
    season_end: pd.Timestamp | str,
    output_path: Path | str,
    title: str = 'Ecological events by day and hour',
    figsize: tuple[float, float] = (7.2, 3.9),
    max_date_ticks: int = 8,
) -> None:
    start_dt = pd.Timestamp(season_start).normalize()
    end_dt = pd.Timestamp(season_end).normalize()
    days = list(pd.date_range(start_dt, end_dt, freq='D'))
    day_index_map = {day: index for index, day in enumerate(days)}
    event_codes = {event_column: index for index, event_column in enumerate(EVENT_SYMBOLS, start=1)}
    multiple_events_code = len(event_codes) + 1
    events_by_hour = {}

    for _, row in events_df.iterrows():
        day_key = pd.Timestamp(row['date']).normalize()
        hour = int(row['hour'])
        event_column = row['event_column']
        if day_key not in day_index_map or not 0 <= hour <= 23 or event_column not in event_codes:
            continue

        events_by_hour.setdefault((day_key, hour), set()).add(event_column)

    matrix = pd.DataFrame(0, index=range(24), columns=days, dtype=int)
    for (day_key, hour), event_columns in events_by_hour.items():
        if len(event_columns) == 1:
            matrix.at[hour, day_key] = event_codes[next(iter(event_columns))]
        else:
            matrix.at[hour, day_key] = multiple_events_code

    fig, ax = plt.subplots(figsize=figsize)
    colors = ['#ffffff'] + [EVENT_COLORS[event_column] for event_column in EVENT_SYMBOLS] + ['#111827']
    cmap = ListedColormap(colors, name='ecological_events')
    norm = BoundaryNorm(np.arange(-0.5, len(colors) + 0.5, 1), cmap.N, clip=True)
    ax.imshow(matrix.values, aspect='auto', origin='lower', cmap=cmap, norm=norm)

    season_days = len(days)
    tick_count = min(max_date_ticks, max(1, season_days))
    tick_positions = sorted(set(np.linspace(0, season_days - 1, tick_count, dtype=int)))
    tick_labels = [days[position].strftime('%b %d') for position in tick_positions]

    ax.set_xlim(-0.5, season_days - 0.5)
    ax.set_ylim(-0.5, 23.5)
    ax.set_xticks(tick_positions)
    ax.set_xticklabels(tick_labels)
    ax.set_yticks(range(0, 24, 3))
    ax.set_xlabel('Day of season', labelpad=8)
    ax.set_ylabel('Hour of day')
    ax.set_title(title)
    legend_handles = [
        Patch(
            facecolor=EVENT_COLORS[event_column],
            edgecolor='#374151',
            label=label,
        )
        for event_column, (_, label) in EVENT_SYMBOLS.items()
        if event_column in set(events_df['event_column'])
    ]
    if multiple_events_code in set(matrix.to_numpy().ravel()):
        legend_handles.append(Patch(facecolor='#111827', edgecolor='#374151', label='Multiple Events'))

    fig.tight_layout()
    if legend_handles:
        ax.legend(
            handles=legend_handles,
            title='Events',
            loc='upper center',
            bbox_to_anchor=(0.5, -0.22),
            ncol=min(len(legend_handles), 3),
            frameon=True,
        )

    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, dpi=150, bbox_inches='tight')
    plt.close(fig)


def plot_weather_hourly_average_heatmaps(
    hourly_weather_df: pd.DataFrame,
    season_start: pd.Timestamp | str,
    season_end: pd.Timestamp | str,
    output_dir: Path | str,
    measurement_columns=None,
) -> list[Path]:
    output_dir = Path(output_dir)
    measurement_columns = list(measurement_columns or [
        column
        for column in WEATHER_MEASUREMENT_LABELS
        if column in hourly_weather_df.columns
    ])
    output_paths = []

    for column in measurement_columns:
        if column not in hourly_weather_df.columns:
            continue

        label = WEATHER_MEASUREMENT_LABELS.get(column, column)
        plot_df = hourly_weather_df[['date', 'hour', column]].rename(columns={column: 'count'})
        output_path = output_dir / f'{column}.png'
        plot_season_heatmap(
            hourly_counts_df=plot_df,
            season_start=season_start,
            season_end=season_end,
            output_path=output_path,
            cmap='viridis',
            title=f'Weather: {label}',
            colorbar_label=label,
        )
        output_paths.append(output_path)

    return output_paths


def plot_season_wind_rose(weather_df: pd.DataFrame, output_path: Path | str) -> pd.DataFrame:
    working = weather_df[['wind_speed_last', 'wind_dir_last']].copy()
    working['wind_speed_last'] = pd.to_numeric(working['wind_speed_last'], errors='coerce')
    working['wind_dir_last'] = pd.to_numeric(working['wind_dir_last'], errors='coerce') % 360.0
    working = working.dropna()
    if working.empty:
        raise ValueError('No valid wind speed and direction rows available for wind rose plotting')

    direction_labels = [
        'N', 'NNE', 'NE', 'ENE', 'E', 'ESE', 'SE', 'SSE',
        'S', 'SSW', 'SW', 'WSW', 'W', 'WNW', 'NW', 'NNW',
    ]
    direction_edges = np.linspace(0.0, 360.0, len(direction_labels) + 1)
    speed_edges = np.array([0.0, 0.5, 2.0, 5.0, 8.0, np.inf])
    speed_labels = ['0-0.5', '0.5-2', '2-5', '5-8', '8+']
    speed_colors = ['#dbeafe', '#93c5fd', '#60a5fa', '#2563eb', '#1e3a8a']

    direction_bin = pd.cut(
        working['wind_dir_last'],
        bins=direction_edges,
        right=False,
        include_lowest=True,
        labels=False,
    ).astype(int)
    speed_band = pd.cut(
        working['wind_speed_last'],
        bins=speed_edges,
        right=False,
        include_lowest=True,
        labels=speed_labels,
    )

    rose_counts = (
        pd.DataFrame({'direction_bin': direction_bin, 'speed_band': speed_band})
        .dropna(subset=['speed_band'])
        .groupby(['direction_bin', 'speed_band'], observed=False)
        .size()
        .unstack(fill_value=0)
        .reindex(index=range(len(direction_labels)), columns=speed_labels, fill_value=0)
    )
    total_count = int(rose_counts.to_numpy().sum())
    if total_count == 0:
        raise ValueError('No valid wind speed rows available for wind rose plotting')

    rose_percent = rose_counts / total_count * 100.0

    theta = np.deg2rad(np.arange(0.0, 360.0, 360.0 / len(direction_labels)))
    width = np.deg2rad(360.0 / len(direction_labels)) * 0.9

    fig, ax = plt.subplots(figsize=(7.2, 7.2), subplot_kw={'projection': 'polar'})
    ax.set_theta_zero_location('N')
    ax.set_theta_direction(-1)

    bottom = np.zeros(len(direction_labels), dtype=float)
    for speed_label, color in zip(speed_labels, speed_colors):
        values = rose_percent[speed_label].to_numpy(dtype=float)
        ax.bar(
            theta,
            values,
            width=width,
            bottom=bottom,
            color=color,
            edgecolor='white',
            linewidth=0.8,
            label=f'{speed_label} m/s',
        )
        bottom += values

    radius_top = max(5.0, np.ceil(bottom.max() / 5.0) * 5.0)
    radius_ticks = np.linspace(radius_top / 4.0, radius_top, 4)
    ax.set_ylim(0.0, radius_top)
    ax.set_yticks(radius_ticks)
    ax.set_yticklabels([f'{tick:.0f}%' for tick in radius_ticks])
    ax.set_xticks(theta)
    ax.set_xticklabels(direction_labels)
    ax.set_title('Season Wind Rose', va='bottom')
    ax.legend(loc='upper left', bbox_to_anchor=(1.02, 1.08), title='Wind speed')

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(output_path, dpi=150, bbox_inches='tight')
    plt.close(fig)

    rose_export = rose_percent.reset_index(names='direction_bin')
    rose_export.insert(1, 'direction_label', direction_labels)
    return rose_export
