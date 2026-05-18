"""
Generazione delle mappe interattive ADS-B.

Produce una mappa delle traiettorie campionate e una heatmap della densità
spaziale. Le mappe sono pensate come supporto esplorativo: il campionamento
serve a rendere il file HTML gestibile senza cambiare l'area osservata.

Riferimenti consultati:
- Folium documentation, "Vector layers" e "HeatMap plugin":
  python-visualization.github.io/folium/
- OpenStreetMap contributors / CartoDB Positron tile style.
- M. Schäfer et al., "Bringing up OpenSky", IPSN 2014:
  s3.opensky-network.org/website-public-files/publications/ipsn2014.pdf
"""

from pathlib import Path

import folium
import numpy as np
import pandas as pd
from folium.plugins import HeatMap, MiniMap


FLAGGED_CSV = Path("output/df_flagged.csv")
OUT_DIR = Path("output/mappe")

TILE_STYLE = "CartoDB positron"
ZOOM = 6

COLOR_TRAJECTORY = "#4f98a3"
OPACITY_TRAJECTORY = 0.5
WEIGHT_TRAJECTORY = 0.8

MAX_TRAJECTORY_ROWS = 300_000
MAX_TRAJECTORY_FLIGHTS = 3_000
MAX_HEATMAP_POINTS = 200_000
RANDOM_SEED = 42

HEATMAP_RADIUS = 6
HEATMAP_BLUR = 8
HEATMAP_GRADIENT = {
    0.2: "#01696f",
    0.5: "#d19900",
    0.8: "#a12c7b",
    1.0: "#ffffff",
}


def load_position_data(path: Path) -> pd.DataFrame:
    print("Caricamento dati...")
    df = pd.read_csv(path, low_memory=False)
    df["timestamp"] = pd.to_datetime(
        df["timestamp"], utc=True, format="ISO8601", cache=False
    )
    for col in ["lat", "lon", "gs", "alt_baro", "accel"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    df = df.dropna(subset=["lat", "lon"])
    print(f"  Righe con posizione: {len(df):,}")
    return df


def base_map(df: pd.DataFrame) -> folium.Map:
    center = [df["lat"].median(), df["lon"].median()]
    m = folium.Map(location=center, zoom_start=ZOOM, tiles=TILE_STYLE)
    MiniMap(toggle_display=True).add_to(m)
    return m


def save_trajectory_map(df: pd.DataFrame) -> None:
    print("\nMappa 1: traiettorie campionate")
    m = base_map(df)

    sample = (
        df.sample(min(MAX_TRAJECTORY_ROWS, len(df)), random_state=RANDOM_SEED)
        .sort_values("timestamp")
        .copy()
    )
    flight_ids = sample["flight_id"].unique()
    rng = np.random.default_rng(RANDOM_SEED)
    if len(flight_ids) > MAX_TRAJECTORY_FLIGHTS:
        flight_ids = rng.choice(flight_ids, MAX_TRAJECTORY_FLIGHTS, replace=False)

    for flight_id in flight_ids:
        segment = sample[sample["flight_id"] == flight_id].sort_values("timestamp")
        coords = segment[["lat", "lon"]].dropna().values.tolist()
        if len(coords) < 2:
            continue
        folium.PolyLine(
            coords,
            color=COLOR_TRAJECTORY,
            weight=WEIGHT_TRAJECTORY,
            opacity=OPACITY_TRAJECTORY,
        ).add_to(m)

    path = OUT_DIR / "mappa_traiettorie.html"
    m.save(path)
    print(f"  Salvata: {path}")


def save_heatmap(df: pd.DataFrame) -> None:
    print("\nMappa 2: heatmap posizioni")
    m = base_map(df)

    heat_data = (
        df[["lat", "lon"]]
        .dropna()
        .sample(min(MAX_HEATMAP_POINTS, len(df)), random_state=RANDOM_SEED)
        .values.tolist()
    )
    HeatMap(
        heat_data,
        min_opacity=0.3,
        radius=HEATMAP_RADIUS,
        blur=HEATMAP_BLUR,
        max_zoom=10,
        gradient=HEATMAP_GRADIENT,
    ).add_to(m)

    path = OUT_DIR / "mappa_heatmap.html"
    m.save(path)
    print(f"  Salvata: {path}")


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    df = load_position_data(FLAGGED_CSV)
    save_trajectory_map(df)
    save_heatmap(df)


if __name__ == "__main__":
    main()
