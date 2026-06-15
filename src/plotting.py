import json
import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.colors import LinearSegmentedColormap
from datetime import timedelta
from pathlib import Path

from src.common import load_line_list, round_to_nearest_minute, parse_file_start_time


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


EVENT_SYMBOLS = {
    'EggDate': ('E', 'Egg date'),
    'HatchDate': ('H', 'Hatch date'),
    'ChickGoneDate': ('G', 'Chick gone date'),
    'EggLossDate': ('X', 'Egg loss date'),
    'ChickLossDate': ('D', 'Chick loss date'),
}
STAGED_COVERAGE_SERIES = {
    'main_data_opus': {
        'release': 'main_data',
        'extension': '.opus',
        'title': 'Main data OPUS unique start times per hour',
    },
    'main_data_mkv': {
        'release': 'main_data',
        'extension': '.mkv',
        'title': 'Main data MKV unique start times per hour',
    },
    'complementary_data_wav': {
        'release': 'complementary_data',
        'extension': '.wav',
        'title': 'Complementary data WAV unique start times per hour',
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


def staged_coverage_series_key(file_path):
    path = Path(file_path)
    path_parts = set(path.parts)
    suffix = path.suffix.lower()

    for series_key, series_config in STAGED_COVERAGE_SERIES.items():
        if series_config['release'] in path_parts and suffix == series_config['extension']:
            return series_key

    return None


def hourly_counts_from_start_times(start_times):
    hourly_counts = {}
    for start_time in start_times:
        count_key = (start_time.date(), start_time.hour)
        hourly_counts[count_key] = hourly_counts.get(count_key, 0) + 1

    season_start = pd.Timestamp(min(start_times)).normalize()
    season_end = pd.Timestamp(max(start_times)).normalize()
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


def count_staged_unique_start_times_by_hour(staged_dir):
    start_times_by_series = {series_key: set() for series_key in STAGED_COVERAGE_SERIES}
    skipped_files = []

    for file_path in Path(staged_dir).rglob('*'):
        if not file_path.is_file():
            continue

        series_key = staged_coverage_series_key(file_path)
        if series_key is None:
            continue

        start_time = parse_file_start_time(file_path)
        if start_time is None:
            skipped_files.append(file_path)
            continue

        start_times_by_series[series_key].add(round_to_nearest_minute(start_time))

    hourly_counts_by_series = {}
    for series_key, start_times in start_times_by_series.items():
        if start_times:
            hourly_counts_by_series[series_key] = hourly_counts_from_start_times(start_times)

    if not hourly_counts_by_series:
        raise ValueError(f'No staged audio or video start times found in {staged_dir}')

    return hourly_counts_by_series, skipped_files


def load_ecological_event_symbols(events_csv_path, season_start=None, season_end=None):
    events = pd.read_csv(events_csv_path)
    symbols_by_hour = {}

    for event_column, (symbol, label) in EVENT_SYMBOLS.items():
        if event_column not in events.columns:
            continue

        for event_time in pd.to_datetime(events[event_column], errors='coerce').dropna():
            event_date = event_time.normalize()
            if season_start is not None and event_date < pd.Timestamp(season_start).normalize():
                continue
            if season_end is not None and event_date > pd.Timestamp(season_end).normalize():
                continue

            key = (event_date, event_time.hour)
            symbols_by_hour.setdefault(key, set()).add(symbol)

    rows = [
        {
            'date': date,
            'hour': hour,
            'symbol': '+'.join(event_symbol for event_symbol, _ in EVENT_SYMBOLS.values() if event_symbol in symbols),
            'label': ' / '.join(label for event_symbol, label in EVENT_SYMBOLS.values() if event_symbol in symbols),
        }
        for (date, hour), symbols in sorted(symbols_by_hour.items())
    ]
    symbols_df = pd.DataFrame(rows, columns=['date', 'hour', 'symbol', 'label'])
    symbols_df.attrs['legend_labels'] = {
        symbol: label
        for symbol, label in EVENT_SYMBOLS.values()
    }

    return symbols_df


def load_microphone_ledges(config_path):
    with open(config_path, 'r') as f:
        config = json.load(f)

    return {
        int(channel): microphone['ledge']
        for channel, microphone in config['microphones'].items()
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
    # 1. Prepare Date Range and Matrix
    start_dt = pd.Timestamp(season_start).normalize()
    end_dt = pd.Timestamp(season_end).normalize()
    days = list(pd.date_range(start_dt, end_dt, freq="D"))
    
    # Initialize a 24xN matrix with NaNs (or 0s)
    matrix = pd.DataFrame(np.nan, index=range(24), columns=days, dtype=float)

    # Populate counts matrix
    for _, row in hourly_counts_df.iterrows():
        day_key = pd.Timestamp(row["date"]).normalize()
        hour = int(row["hour"])
        if day_key in matrix.columns and 0 <= hour <= 23:
            matrix.at[hour, day_key] = float(row["count"])

    # 2. Setup Plot
    fig, ax = plt.subplots(figsize=figsize)
    
    # Draw Heatmap
    cmap_object = plt.get_cmap(cmap) if isinstance(cmap, str) else cmap
    image = ax.imshow(
        matrix.values,
        aspect="auto",
        origin="lower",  # 0 at bottom, 23 at top
        cmap=cmap_object,
        vmin=vmin,
        vmax=vmax if vmax is not None else matrix.max().max() if not pd.isna(matrix.max().max()) else 1
    )
    
    # Add Colorbar
    colorbar = fig.colorbar(image, ax=ax, pad=0.02)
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
        legend_map = dict(hourly_symbols_df.attrs.get('legend_labels', {}))
        
        for _, row in hourly_symbols_df.iterrows():
            day_key = pd.Timestamp(row["date"]).normalize()
            hour = int(row["hour"])
            symbol = str(row["symbol"]).strip()
            label = str(row.get("label", "Event")).strip()
            
            # If coordinates are valid, place the text in the cell
            if day_key in day_index_map and 0 <= hour <= 23 and symbol:
                x_coord = day_index_map[day_key]
                y_coord = hour
                
                ax.text(
                    x=x_coord,
                    y=y_coord,
                    s=symbol,
                    ha="center",
                    va="center",
                    fontsize=10,
                    color="black",
                    fontweight="bold",
                    zorder=4
                )
                
                if symbol not in legend_map and '+' not in symbol:
                    legend_map[symbol] = label

        # Draw custom legend for symbols
        if legend_map:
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