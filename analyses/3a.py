"""
Generazione delle figure statistiche per la tesi.

Input atteso:
    output/df_flagged.csv

Output:
    output/figure/*.png

Riferimenti consultati:
- Matplotlib documentation, "Customizing Matplotlib with style sheets":
  matplotlib.org/stable/users/explain/customizing.html
- J. Sun, "The 1090 Megahertz Riddle", mode-s.org/1090mhz/
- M. Schäfer et al., "Bringing up OpenSky", IPSN 2014:
  s3.opensky-network.org/website-public-files/publications/ipsn2014.pdf
"""

from pathlib import Path

import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
import numpy as np
import pandas as pd


FLAGGED_CSV = Path("output/df_flagged.csv")
SOURCE_CSV = Path("adsb_log.csv")
OUT_DIR = Path("output/figure")

COLOR_MAIN = "#01696f"
COLOR_ANOM = "#a12c7b"
COLOR_WARN = "#d19900"
COLOR_GRAY = "#7a7974"

FLAG_COLUMNS = [
    "flag_gs",
    "flag_alt",
    "flag_baro",
    "flag_roll",
    "flag_accel",
    "flag_jump",
]

FLAG_LABELS = [
    "Velocità > 600 kt",
    "Altitudine impossibile",
    "Rateo > 6.000 fpm",
    "Angolo di rollio > 35°",
    "Accelerazione > 3,10 kt/s",
    "Salto > 50 km",
]


def configure_matplotlib() -> None:
    plt.rcParams.update(
        {
            "figure.dpi": 150,
            "savefig.dpi": 300,
            "savefig.bbox": "tight",
            "font.family": "serif",
            "font.size": 11,
            "axes.titlesize": 12,
            "axes.labelsize": 11,
            "xtick.labelsize": 10,
            "ytick.labelsize": 10,
            "legend.fontsize": 10,
            "axes.spines.top": False,
            "axes.spines.right": False,
            "axes.grid": True,
            "grid.alpha": 0.3,
            "grid.linestyle": "--",
        }
    )


def format_it(value: float) -> str:
    return f"{int(value):,}".replace(",", ".")


def italian_axis_formatter(value: float, _pos: int) -> str:
    if value >= 1_000_000:
        return f"{value / 1e6:.1f}M"
    if value >= 1_000:
        return f"{int(value):,}".replace(",", ".")
    return f"{int(value)}"


ITA_FORMATTER = mticker.FuncFormatter(italian_axis_formatter)


def load_flagged_data(path: Path) -> pd.DataFrame:
    print("Caricamento dati...")
    df = pd.read_csv(path, low_memory=False)
    df["timestamp"] = pd.to_datetime(
        df["timestamp"], utc=True, format="ISO8601", cache=False
    )
    for col in ["gs", "alt_baro", "baro_rate", "roll", "accel"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    print(f"  Righe: {len(df):,}  |  Anomalie: {df['anomaly'].sum():,}")
    return df


def save_figure(fig: plt.Figure, filename: str) -> None:
    fig.savefig(OUT_DIR / filename)
    plt.close(fig)


def plot_percentile_lines(
    ax: plt.Axes,
    series: pd.Series,
    percentiles: list[int],
    unit: str,
) -> None:
    for p in percentiles:
        value = np.percentile(series, p)
        linestyle = "-" if p == 50 else ":"
        label_value = format_it(value) if unit in {"ft", "fpm"} else f"{value:.1f}"
        if unit == "kt":
            label_value = f"{value:.0f}"
        unit_sep = "" if unit == "°" else " "
        ax.axvline(
            value,
            color=COLOR_ANOM,
            linestyle=linestyle,
            linewidth=1.2,
            label=f"p{p} = {label_value}{unit_sep}{unit}",
        )


def plot_horizontal_boxplot(
    ax: plt.Axes,
    series: pd.Series,
    xlabel: str,
    title: str,
    threshold: float | None = None,
    threshold_label: str | None = None,
) -> None:
    ax.boxplot(
        series,
        vert=False,
        widths=0.45,
        whis=(5, 95),
        showfliers=False,
        patch_artist=True,
        boxprops={"facecolor": COLOR_MAIN, "edgecolor": COLOR_MAIN, "alpha": 0.75},
        medianprops={"color": "white", "linewidth": 1.6},
        whiskerprops={"color": COLOR_GRAY, "linewidth": 1.2},
        capprops={"color": COLOR_GRAY, "linewidth": 1.2},
    )
    if threshold is not None:
        ax.axvline(
            threshold,
            color=COLOR_ANOM,
            linewidth=1.5,
            label=threshold_label or f"Soglia {threshold:g}",
        )
        ax.legend()
    ax.set_xlabel(xlabel)
    ax.set_yticks([])
    ax.set_title(title)


def plot_altitude_speed(df: pd.DataFrame) -> None:
    print("Grafico 1: Altitudine + velocità al suolo")
    altitude = df["alt_baro"].dropna()
    altitude = altitude[(altitude > -500) & (altitude < 60_000)]

    ground_speed = df["gs"].dropna()
    ground_speed = ground_speed[(ground_speed > 0) & (ground_speed < 700)]

    fig, axes = plt.subplots(
        2,
        2,
        figsize=(13, 6),
        gridspec_kw={"height_ratios": [3, 1]},
    )

    axes[0, 0].hist(
        altitude,
        bins=80,
        color=COLOR_MAIN,
        edgecolor="white",
        linewidth=0.3,
        alpha=0.85,
    )
    plot_percentile_lines(axes[0, 0], altitude, [5, 50, 95], "ft")
    axes[0, 0].set_xlabel("Altitudine barometrica (ft)")
    axes[0, 0].xaxis.set_major_formatter(ITA_FORMATTER)
    axes[0, 0].xaxis.set_major_locator(mticker.MultipleLocator(10_000))
    axes[0, 0].set_xlim(-500, 50_000)
    axes[0, 0].set_ylabel("Numero di messaggi")
    axes[0, 0].yaxis.set_major_formatter(ITA_FORMATTER)
    axes[0, 0].set_title("Altitudine barometrica")
    axes[0, 0].legend()

    axes[0, 1].hist(
        ground_speed,
        bins=80,
        color=COLOR_MAIN,
        edgecolor="white",
        linewidth=0.3,
        alpha=0.85,
    )
    plot_percentile_lines(axes[0, 1], ground_speed, [5, 50, 95], "kt")
    axes[0, 1].set_xlabel("Velocità al suolo (kt)")
    axes[0, 1].set_ylabel("Numero di messaggi")
    axes[0, 1].yaxis.set_major_formatter(ITA_FORMATTER)
    axes[0, 1].xaxis.set_major_locator(mticker.MultipleLocator(100))
    axes[0, 1].set_xlim(0, 600)
    axes[0, 1].set_title("Velocita' al suolo")
    axes[0, 1].legend()

    plot_horizontal_boxplot(
        axes[1, 0],
        altitude,
        "Altitudine barometrica (ft)",
        "Box plot",
    )
    axes[1, 0].xaxis.set_major_formatter(ITA_FORMATTER)
    axes[1, 0].xaxis.set_major_locator(mticker.MultipleLocator(10_000))
    axes[1, 0].set_xlim(-500, 50_000)
    plot_horizontal_boxplot(
        axes[1, 1],
        ground_speed,
        "Velocità al suolo (kt)",
        "Box plot",
    )
    axes[1, 1].xaxis.set_major_locator(mticker.MultipleLocator(100))
    axes[1, 1].set_xlim(0, 600)

    fig.suptitle("Parametri cinematici di crociera", fontsize=12)
    fig.tight_layout()
    save_figure(fig, "altitude-speed.png")


def plot_baro_rate(df: pd.DataFrame) -> None:
    print("Grafico 2: Rateo di variazione di quota")
    baro = df["baro_rate"].dropna()
    baro = baro[(baro > -8_000) & (baro < 8_000)]

    fig, axes = plt.subplots(1, 2, figsize=(12, 4))
    for ax, log_scale, title in zip(
        axes, [False, True], ["Scala lineare", "Scala logaritmica"]
    ):
        ax.hist(
            baro,
            bins=100,
            color=COLOR_MAIN,
            edgecolor="white",
            linewidth=0.3,
            alpha=0.85,
        )
        plot_percentile_lines(ax, baro, [5, 95], "fpm")
        if log_scale:
            ax.set_yscale("log")
        else:
            ax.yaxis.set_major_formatter(ITA_FORMATTER)
        ax.set_xlabel("Variazione di quota (fpm)")
        ax.set_ylabel("Numero di messaggi")
        ax.set_title(title)
        ax.legend()

    fig.suptitle("Distribuzione del tasso di variazione di quota", fontsize=12)
    fig.tight_layout()
    save_figure(fig, "baro.png")


def plot_roll(df: pd.DataFrame) -> None:
    print("Grafico 3: Angolo di rollio")
    roll = df["roll"].dropna()
    roll = roll[(roll > -60) & (roll < 60)]

    fig, axes = plt.subplots(1, 2, figsize=(12, 4))
    for ax, log_scale, title in zip(
        axes, [False, True], ["Scala lineare", "Scala logaritmica"]
    ):
        ax.hist(
            roll,
            bins=80,
            color=COLOR_MAIN,
            edgecolor="white",
            linewidth=0.3,
            alpha=0.85,
        )
        plot_percentile_lines(ax, roll, [1, 99], "°")
        if log_scale:
            ax.set_yscale("log")
        else:
            ax.yaxis.set_major_formatter(ITA_FORMATTER)
        ax.set_xlabel("Angolo di rollio (°)")
        ax.set_ylabel("Numero di messaggi")
        ax.set_title(title)
        ax.legend()

    fig.suptitle("Distribuzione dell'angolo di rollio", fontsize=12)
    fig.tight_layout()
    save_figure(fig, "roll.png")


def plot_acceleration(df: pd.DataFrame) -> None:
    print("Grafico 4: Accelerazione")
    accel = df["accel"].dropna()
    accel = accel[(accel > 0) & (accel < 20)]

    fig, axes = plt.subplots(1, 2, figsize=(12, 4))

    axes[0].hist(
        accel,
        bins=100,
        color=COLOR_MAIN,
        edgecolor="white",
        linewidth=0.3,
        alpha=0.85,
    )
    axes[0].axvline(3.10, color=COLOR_ANOM, linewidth=1.5, label="Soglia 3,10 kt/s")
    axes[0].yaxis.set_major_formatter(ITA_FORMATTER)
    axes[0].set_xlabel("Accelerazione (kt/s)")
    axes[0].set_ylabel("Numero di messaggi")
    axes[0].set_title("Scala lineare")
    axes[0].legend()

    accel_tail = accel[accel > 0.5]
    axes[1].hist(
        accel_tail,
        bins=80,
        color=COLOR_MAIN,
        edgecolor="white",
        linewidth=0.3,
        alpha=0.85,
    )
    axes[1].axvline(3.10, color=COLOR_ANOM, linewidth=1.5, label="Soglia 3,10 kt/s")
    axes[1].set_yscale("log")
    axes[1].set_xlabel("Accelerazione (kt/s)")
    axes[1].set_ylabel("Numero di messaggi (scala log)")
    axes[1].set_title("Scala logaritmica")
    axes[1].legend()

    fig.suptitle("Distribuzione dell'accelerazione", fontsize=12)
    fig.tight_layout()
    save_figure(fig, "acceleration.png")


def plot_time_and_flags(df: pd.DataFrame) -> None:
    print("Grafico 5: Orario + flag anomalie")
    df["hour_it"] = (df["timestamp"].dt.hour + 2) % 24
    hourly = df.groupby("hour_it")["hex"].nunique().sort_index()
    hourly = hourly[hourly.index != 0]

    counts = [int(df[flag].sum()) for flag in FLAG_COLUMNS]
    max_count = max(counts)
    flag_colors = [COLOR_ANOM if count == max_count else COLOR_GRAY for count in counts]

    fig, axes = plt.subplots(1, 2, figsize=(14, 4))

    bars = axes[0].bar(
        hourly.index,
        hourly.values,
        color=COLOR_MAIN,
        edgecolor="white",
        linewidth=0.3,
        alpha=0.85,
        width=0.7,
    )
    axes[0].set_xlabel("Ora locale (CEST, UTC+2)")
    axes[0].set_ylabel("Aerei unici")
    axes[0].set_title("Aerei unici per ora")
    axes[0].set_xticks(hourly.index)
    axes[0].yaxis.set_major_formatter(ITA_FORMATTER)
    for bar, value in zip(bars, hourly.values):
        axes[0].text(
            bar.get_x() + bar.get_width() / 2,
            bar.get_height() + 5,
            format_it(value),
            ha="center",
            va="bottom",
            fontsize=7.5,
            color=COLOR_GRAY,
        )

    h_bars = axes[1].barh(
        FLAG_LABELS,
        counts,
        color=flag_colors,
        edgecolor="white",
        linewidth=0.3,
        alpha=0.9,
    )
    axes[1].set_xscale("log")
    axes[1].set_xlabel("Messaggi anomali")
    axes[1].set_title("Messaggi anomali per tipo di flag")
    axes[1].invert_yaxis()
    for bar, value in zip(h_bars, counts):
        if value > 0:
            axes[1].text(
                value * 1.15,
                bar.get_y() + bar.get_height() / 2,
                format_it(value),
                va="center",
                fontsize=9,
            )
    axes[1].set_xlim(0.5, max_count * 4)

    fig.suptitle("Analisi temporale e anomalie rilevate", fontsize=12)
    fig.tight_layout()
    save_figure(fig, "time-flags.png")


def plot_transponder_versions(source_csv: Path) -> None:
    print("Grafico 6: Versione transponder")
    raw_version = pd.read_csv(source_csv, usecols=["version"], low_memory=False)
    versions = raw_version["version"].replace("", np.nan).fillna("N/D").astype(str)
    versions = versions[versions.str.lower() != "version"]
    counts = versions.value_counts()

    labels_map = {
        "2": "v2 — moderno",
        "0": "v0 — legacy",
        "N/D": "Non disponibile",
        "1": "v1 - transizione",
    }
    labels = [labels_map.get(key, key) for key in counts.index]
    percentages = counts.values / counts.values.sum() * 100
    colors = [COLOR_MAIN, COLOR_GRAY, COLOR_WARN, COLOR_ANOM][: len(counts)]

    fig, ax = plt.subplots(figsize=(9, 4))
    bars = ax.barh(
        labels,
        counts.values,
        color=colors,
        edgecolor="white",
        linewidth=0.5,
        alpha=0.9,
        height=0.55,
    )
    ax.set_xscale("log")
    ax.set_xlabel("Numero di messaggi")
    ax.set_title("Distribuzione della versione del transponder ADS-B")
    ax.invert_yaxis()
    ax.grid(axis="x", alpha=0.3, linestyle="--")
    ax.grid(axis="y", visible=False)

    for bar, value, pct in zip(bars, counts.values, percentages):
        ax.text(
            value * 1.15,
            bar.get_y() + bar.get_height() / 2,
            f"{format_it(value)}  ({pct:.2f}%)",
            va="center",
            fontsize=10,
        )

    ax.set_xlim(1, max(counts.values) * 5)
    fig.tight_layout()
    save_figure(fig, "transponder.png")


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    configure_matplotlib()

    df = load_flagged_data(FLAGGED_CSV)
    plot_altitude_speed(df)
    plot_baro_rate(df)
    plot_roll(df)
    plot_acceleration(df)
    plot_time_and_flags(df)
    plot_transponder_versions(SOURCE_CSV)

    print(f"\nGenerazione grafici conclusa. Immagini salvate in: {OUT_DIR}/")


if __name__ == "__main__":
    main()
