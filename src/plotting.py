import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from pathlib import Path

def plot_season_heatmap(
    hourly_counts_df: pd.DataFrame,
    season_start: pd.Timestamp | str,
    season_end: pd.Timestamp | str,
    output_path: Path | str,
    hourly_symbols_df: pd.DataFrame | None = None,
    cmap: str = "RdYlGn",
    title: str = "Hourly Valid Counts",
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
    fig, ax = plt.subplots(figsize=(max(10, len(days) * 0.14), 6))
    
    # Draw Heatmap
    image = ax.imshow(
        matrix.values,
        aspect="auto",
        origin="lower",  # 0 at bottom, 23 at top
        cmap=plt.get_cmap(cmap),
        vmin=0, 
        vmax=matrix.max().max() if not pd.isna(matrix.max().max()) else 1
    )
    
    # Add Colorbar
    colorbar = fig.colorbar(image, ax=ax, pad=0.02)
    colorbar.set_label("Count")

    # Format Axes
    step = max(1, len(days) // 12)
    tick_positions = list(range(0, len(days), step))
    tick_labels = [days[i].strftime("%Y-%m-%d") for i in tick_positions]

    ax.set_xticks(tick_positions)
    ax.set_xticklabels(tick_labels, rotation=45, ha="right")
    ax.set_yticks(range(24))
    ax.set_ylabel("Hour of day")
    ax.set_xlabel("Date")
    ax.set_title(title)

    # 3. Decorate with Symbols (if provided)
    if hourly_symbols_df is not None and not hourly_symbols_df.empty:
        day_index_map = {d: i for i, d in enumerate(days)}
        legend_map = {}  # Store unique symbols and their labels for the legend
        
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
                
                # Register symbol for legend
                if symbol not in legend_map:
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
                loc="upper left",
                bbox_to_anchor=(1.01, 1.0),
                frameon=True,
            )

    # 4. Save and close
    fig.tight_layout()
    fig.savefig(output_path, dpi=150, bbox_inches="tight")
    plt.close(fig)