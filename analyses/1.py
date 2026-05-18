"""
Analisi esplorativa del dataset ADS-B.

Lo script produce una baseline descrittiva dei principali campi cinematici,
segmenta le osservazioni in voli e ricava statistiche utili per calibrare le
soglie usate negli script successivi.

Riferimenti consultati:
- J. Sun, "The 1090 Megahertz Riddle", mode-s.org/1090mhz/
- M. Schäfer et al., "Bringing up OpenSky", IPSN 2014:
  s3.opensky-network.org/website-public-files/publications/ipsn2014.pdf
- readsb, README-json.md: github.com/wiedehopf/readsb/blob/dev/README-json.md
"""

from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd


CSV_PATH = Path("adsb_log.csv")
RAW_PATH = Path("raw_log.txt")
OUT_DIR = Path("output")

THR_GAP_FLIGHT = 1_800      # s: gap > 30 min = volo diverso
THR_MIN_MSG_FLIGHT = 50     # messaggi minimi per stimare accelerazioni
THR_DT_ACCEL = 10           # s: intervallo massimo per il calcolo dV/dt

NUMERIC_COLUMNS = ["gs", "alt_baro", "baro_rate", "roll", "lat", "lon"]
FIELDS_TO_CHECK = [
    "lat",
    "lon",
    "alt_baro",
    "gs",
    "baro_rate",
    "track",
    "nav_altitude_mcp",
    "roll",
    "mag_heading",
]


def load_adsb_csv(path: Path) -> pd.DataFrame:
    """Carica il CSV ed elimina eventuali righe-header duplicate."""
    print("Caricamento CSV...")
    df = pd.read_csv(path, low_memory=False)
    df = df[df["timestamp"].astype(str).str.lower() != "timestamp"].copy()
    df["timestamp"] = pd.to_datetime(
        df["timestamp"], utc=True, format="ISO8601", cache=False
    )
    df = df.dropna(subset=["timestamp"])

    for col in NUMERIC_COLUMNS:
        df[col] = pd.to_numeric(
            df[col].replace({"ground": np.nan, "": np.nan}), errors="coerce"
        )

    print(f"  Righe totali: {len(df):,}")
    return df


def print_field_coverage(df: pd.DataFrame) -> None:
    print("\nCopertura campi:")
    for col in FIELDS_TO_CHECK:
        if col not in df.columns:
            continue
        present = df[col].replace("", np.nan).notna().sum()
        pct = present / len(df) * 100
        print(f"  {col:20s}: {present:>8,}  ({pct:.1f}%)")


def print_transponder_versions(df: pd.DataFrame) -> None:
    versions = df["version"].replace("", np.nan).fillna("N/D").astype(str)
    print("\nVersione transponder:")
    print(versions.value_counts().to_string())


def segment_flights(df: pd.DataFrame) -> tuple[pd.DataFrame, int, int]:
    print("\nSegmentazione voli...")
    df = df.sort_values(["hex", "timestamp"]).copy()
    df["dt_raw"] = df.groupby("hex")["timestamp"].diff().dt.total_seconds()
    df["flight_seq"] = df.groupby("hex")["dt_raw"].transform(
        lambda s: (s > THR_GAP_FLIGHT).cumsum()
    )
    df["flight_id"] = df["hex"] + "_" + df["flight_seq"].astype(str)

    n_flights = df["flight_id"].nunique()
    n_aircraft = df["hex"].nunique()
    print(f"  Aerei unici     : {n_aircraft:,}")
    print(f"  Voli unici      : {n_flights:,}")
    print(f"  Media voli/aereo: {n_flights / n_aircraft:.1f}")
    return df, n_aircraft, n_flights


def print_hourly_distribution(df: pd.DataFrame) -> None:
    df["hour"] = df["timestamp"].dt.hour
    print("\nAerei unici per ora:")
    print(df.groupby("hour")["hex"].nunique().to_string())


def filtered_series(df: pd.DataFrame) -> dict[str, pd.Series]:
    gs = df["gs"].dropna()
    alt = df["alt_baro"].dropna()
    baro = df["baro_rate"].dropna()
    roll = df["roll"].dropna()
    return {
        "gs (kt)": gs[(gs > 0) & (gs < 700)],
        "alt_baro (ft)": alt[(alt > -500) & (alt < 60_000)],
        "baro_rate (fpm)": baro[(baro > -10_000) & (baro < 10_000)],
        "roll (°)": roll[(roll > -90) & (roll < 90)],
    }


def print_baseline(series_by_name: dict[str, pd.Series]) -> None:
    print("\n-- BASELINE CINEMATICA --")
    for name, series in series_by_name.items():
        p = np.percentile(series, [1, 5, 25, 50, 75, 95, 99])
        print(f"\n{name}  n={len(series):,}")
        print(
            f"  p1={p[0]:.0f}  p5={p[1]:.0f}  p25={p[2]:.0f}  "
            f"p50={p[3]:.0f}  p75={p[4]:.0f}  p95={p[5]:.0f}  p99={p[6]:.0f}"
        )
        print(
            f"  mean={series.mean():.1f}  std={series.std():.1f}  "
            f"max={series.max():.0f}  min={series.min():.0f}"
        )


def compute_acceleration_baseline(df: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
    print("\nCalcolo accelerazioni per volo...")
    df["dt"] = df.groupby("flight_id")["timestamp"].diff().dt.total_seconds()
    df["dgs"] = df.groupby("flight_id")["gs"].diff()
    df["accel"] = (df["dgs"] / df["dt"]).abs()

    flight_size = df.groupby("flight_id")["flight_id"].transform("count")
    accel_all = df["accel"].dropna()
    accel_all = accel_all[accel_all < 200]

    accel_filtered = df[
        (flight_size >= THR_MIN_MSG_FLIGHT)
        & (df["dt"] > 0)
        & (df["dt"] <= THR_DT_ACCEL)
    ]["accel"].dropna()
    accel_filtered = accel_filtered[accel_filtered < 200]

    print(f"\n  Accelerazione su tutti i voli (n={len(accel_all):,}):")
    p_all = np.percentile(accel_all, [95, 99, 99.9])
    print(
        f"    p95={p_all[0]:.2f}  p99={p_all[1]:.2f}  "
        f"p99.9={p_all[2]:.2f} kt/s"
    )
    print(f"    max osservato: {accel_all.max():.2f} kt/s")

    print(
        f"\n  Accelerazione su voli >= {THR_MIN_MSG_FLIGHT} msg "
        f"(n={len(accel_filtered):,}):"
    )
    p_filtered = np.percentile(accel_filtered, [95, 99, 99.9])
    print(
        f"    p95={p_filtered[0]:.2f}  p99={p_filtered[1]:.2f}  "
        f"p99.9={p_filtered[2]:.2f} kt/s"
    )
    print(f"    max osservato: {accel_filtered.max():.2f} kt/s")
    print(
        "\n  >>> SOGLIA CONSIGLIATA per Script 2 "
        f"(p99.9 filtrata): {p_filtered[2]:.2f} kt/s"
    )

    return accel_all, accel_filtered


def analyze_raw_messages(path: Path) -> tuple[int, int, Counter]:
    print("\nAnalisi file raw...")
    msg_types: Counter[str] = Counter()
    total_raw = 0
    malformed = 0

    with path.open("r", errors="replace") as f:
        for line in f:
            total_raw += 1
            parts = line.strip().split(",", 1)
            if len(parts) < 2:
                malformed += 1
                continue

            hex_msg = parts[1].lstrip("*").rstrip(";")
            length = len(hex_msg)
            if length == 14:
                msg_types["Short (56 bit)"] += 1
            elif length == 28:
                msg_types["Long (112 bit)"] += 1
            else:
                msg_types[f"Altro ({length} hex)"] += 1

    print(f"  Messaggi raw totali: {total_raw:,}")
    print(f"  Malformati         : {malformed:,}")
    for label, count in msg_types.most_common():
        print(f"  {label}: {count:,}  ({count / total_raw * 100:.1f}%)")

    return total_raw, malformed, msg_types


def save_stats(
    series_by_name: dict[str, pd.Series],
    accel_filtered: pd.Series,
    n_aircraft: int,
    n_flights: int,
    total_rows: int,
    raw_total: int,
) -> None:
    gs = series_by_name["gs (kt)"]
    alt = series_by_name["alt_baro (ft)"]
    baro = series_by_name["baro_rate (fpm)"]
    p_accel = np.percentile(accel_filtered, [99, 99.9])

    stats = {
        "gs_mean": gs.mean(),
        "gs_std": gs.std(),
        "gs_p5": np.percentile(gs, 5),
        "gs_p95": np.percentile(gs, 95),
        "alt_mean": alt.mean(),
        "alt_std": alt.std(),
        "alt_p5": np.percentile(alt, 5),
        "alt_p95": np.percentile(alt, 95),
        "baro_p5": np.percentile(baro, 5),
        "baro_p95": np.percentile(baro, 95),
        "accel_p99_filtrata": float(p_accel[0]),
        "accel_p999_filtrata": float(p_accel[1]),
        "n_aerei": n_aircraft,
        "n_voli": n_flights,
        "total_rows": total_rows,
        "raw_total": raw_total,
    }

    OUT_DIR.mkdir(exist_ok=True)
    pd.Series(stats).to_csv(OUT_DIR / "stats.csv")
    print(f"\nStatistiche salvate in {OUT_DIR / 'stats.csv'}")


def main() -> None:
    df = load_adsb_csv(CSV_PATH)
    total_rows = len(df)

    print_field_coverage(df)
    print_transponder_versions(df)

    df, n_aircraft, n_flights = segment_flights(df)
    print_hourly_distribution(df)

    series_by_name = filtered_series(df)
    print_baseline(series_by_name)

    _, accel_filtered = compute_acceleration_baseline(df)
    raw_total, _, _ = analyze_raw_messages(RAW_PATH)
    save_stats(
        series_by_name,
        accel_filtered,
        n_aircraft,
        n_flights,
        total_rows,
        raw_total,
    )


if __name__ == "__main__":
    main()
