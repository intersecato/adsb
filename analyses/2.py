"""
Rilevamento offline delle anomalie nel dataset ADS-B.

Le soglie combinano limiti cinematici ragionevoli con la baseline stimata in
`analyses/1.py`. Il risultato è un dataset arricchito con flag booleani,
usato sia per le tabelle sia per le figure della tesi.

Riferimenti consultati:
- J. Sun, "The 1090 Megahertz Riddle", mode-s.org/1090mhz/
- M. Schäfer et al., "Bringing up OpenSky", IPSN 2014:
  s3.opensky-network.org/website-public-files/publications/ipsn2014.pdf
- readsb, README-json.md: github.com/wiedehopf/readsb/blob/dev/README-json.md
"""

from pathlib import Path

import numpy as np
import pandas as pd


CSV_PATH = Path("adsb_log.csv")
OUT_DIR = Path("output")

# Soglie cinematiche. I valori sono volutamente semplici da giustificare nel
# testo della tesi e coerenti con la baseline prodotta dallo script 1.
THR_GS_MAX = 600          # kt
THR_GS_MIN = 50           # kt
THR_ALT_MAX = 50_000      # ft
THR_ALT_MIN = -500        # ft
THR_BARO_MAX = 6_000      # fpm
THR_ROLL_MAX = 35         # deg
THR_ACCEL = 3.10          # kt/s: p99.9 della baseline filtrata
THR_JUMP_KM = 50          # km in meno di THR_DT_MAX secondi
THR_DT_MAX = 10           # s: finestra per accelerazione e salti
THR_GAP_FLIGHT = 1_800    # s: gap > 30 min = volo diverso
THR_MIN_MSG_FLIGHT = 50   # messaggi minimi per flag dinamici

NUMERIC_COLUMNS = ["gs", "alt_baro", "baro_rate", "roll", "lat", "lon"]
FLAG_COLUMNS = [
    "flag_gs",
    "flag_alt",
    "flag_baro",
    "flag_roll",
    "flag_accel",
    "flag_jump",
]


def load_adsb_csv(path: Path) -> pd.DataFrame:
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

    print(f"  Righe caricate: {len(df):,}")
    return df


def segment_flights(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.Series]:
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

    flight_size = df.groupby("flight_id")["flight_id"].transform("count")
    n_long_flights = (df.groupby("flight_id").size() >= THR_MIN_MSG_FLIGHT).sum()
    print(f"  Voli >= {THR_MIN_MSG_FLIGHT} messaggi: {n_long_flights:,}")
    return df, flight_size


def add_threshold_flags(df: pd.DataFrame) -> pd.DataFrame:
    print("\nFlag anomalie per soglia...")
    df["flag_gs"] = (df["gs"] > THR_GS_MAX) | (df["gs"] < THR_GS_MIN)
    df["flag_alt"] = (df["alt_baro"] > THR_ALT_MAX) | (df["alt_baro"] < THR_ALT_MIN)
    df["flag_baro"] = df["baro_rate"].abs() > THR_BARO_MAX
    df["flag_roll"] = df["roll"].abs() > THR_ROLL_MAX

    for flag in ["flag_gs", "flag_alt", "flag_baro", "flag_roll"]:
        n = df[flag].sum()
        print(f"  {flag:20s}: {n:>8,}  ({n / len(df) * 100:.3f}%)")
    return df


def add_dynamic_flags(df: pd.DataFrame, flight_size: pd.Series) -> pd.DataFrame:
    print("\nCalcolo accelerazioni e salti geografici...")
    df["dt"] = df.groupby("flight_id")["timestamp"].diff().dt.total_seconds()
    df["dgs"] = df.groupby("flight_id")["gs"].diff()
    df["accel"] = (df["dgs"] / df["dt"]).abs()

    valid_window = (
        (df["dt"] > 0)
        & (df["dt"] <= THR_DT_MAX)
        & (flight_size >= THR_MIN_MSG_FLIGHT)
    )
    df["flag_accel"] = (df["accel"] > THR_ACCEL) & valid_window

    # Approssimazione equirettangolare: sufficiente per confronti locali e
    # piu' leggibile della formula completa di Haversine in questa analisi.
    df["dlat"] = df.groupby("flight_id")["lat"].diff()
    df["dlon"] = df.groupby("flight_id")["lon"].diff()
    earth_radius_km = 6_371
    df["dist_km"] = np.sqrt(
        (df["dlat"] * np.pi / 180 * earth_radius_km) ** 2
        + (
            df["dlon"]
            * np.pi
            / 180
            * earth_radius_km
            * np.cos(np.radians(df["lat"]))
        )
        ** 2
    )
    df["flag_jump"] = (df["dist_km"] > THR_JUMP_KM) & valid_window

    for flag in ["flag_accel", "flag_jump"]:
        n = df[flag].sum()
        print(f"  {flag:20s}: {n:>8,}  ({n / len(df) * 100:.3f}%)")
    return df


def print_anomaly_summary(df: pd.DataFrame) -> pd.DataFrame:
    df["anomaly"] = df[FLAG_COLUMNS].any(axis=1)

    n_anom = df["anomaly"].sum()
    n_hex_anom = df[df["anomaly"]]["hex"].nunique()
    n_flights_anom = df[df["anomaly"]]["flight_id"].nunique()
    print(f"\nTotale messaggi anomali : {n_anom:,}  ({n_anom / len(df) * 100:.3f}%)")
    print(f"Aerei coinvolti         : {n_hex_anom:,}")
    print(f"Voli coinvolti          : {n_flights_anom:,}")

    print("\nRiepilogo flag:")
    summary = pd.DataFrame(
        {
            "flag": FLAG_COLUMNS,
            "count": [int(df[f].sum()) for f in FLAG_COLUMNS],
            "pct": [round(df[f].sum() / len(df) * 100, 4) for f in FLAG_COLUMNS],
        }
    )
    print(summary.to_string(index=False))
    return summary


def top_anomalous_flights(df: pd.DataFrame) -> pd.DataFrame:
    print("\nTop 20 voli per messaggi anomali:")
    top_flights = (
        df[df["anomaly"]]
        .groupby("flight_id")
        .agg(
            hex=("hex", "first"),
            n_anomaly=("anomaly", "sum"),
            n_total=("flight_id", "count"),
            durata_min=(
                "timestamp",
                lambda s: (s.max() - s.min()).total_seconds() / 60,
            ),
            flags=(
                "anomaly",
                lambda s: ", ".join(
                    flag for flag in FLAG_COLUMNS if df.loc[s.index, flag].any()
                ),
            ),
        )
        .assign(pct=lambda t: t["n_anomaly"] / t["n_total"] * 100)
        .sort_values("n_anomaly", ascending=False)
        .head(20)
    )
    print(top_flights.to_string())
    return top_flights


def save_outputs(
    df: pd.DataFrame,
    top_flights: pd.DataFrame,
    summary: pd.DataFrame,
) -> None:
    OUT_DIR.mkdir(exist_ok=True)

    anomalies_path = OUT_DIR / "anomalie.csv"
    top_path = OUT_DIR / "top_voli_anomali.csv"
    summary_path = OUT_DIR / "anomalie_summary.csv"
    flagged_path = OUT_DIR / "df_flagged.csv"

    df[df["anomaly"]].to_csv(anomalies_path, index=False)
    print(f"\nAnomalie salvate in {anomalies_path}")

    top_flights.to_csv(top_path)
    print(f"Top voli salvati in {top_path}")

    summary.to_csv(summary_path, index=False)
    print(f"Summary salvato in {summary_path}")

    output_columns = [
        "timestamp",
        "hex",
        "flight_id",
        "lat",
        "lon",
        "gs",
        "alt_baro",
        "baro_rate",
        "roll",
        "accel",
        "dist_km",
        "anomaly",
        *FLAG_COLUMNS,
    ]
    df[output_columns].to_csv(flagged_path, index=False)
    print(f"Dataset flaggato salvato in {flagged_path}")


def main() -> None:
    df = load_adsb_csv(CSV_PATH)
    df, flight_size = segment_flights(df)
    df = add_threshold_flags(df)
    df = add_dynamic_flags(df, flight_size)
    summary = print_anomaly_summary(df)
    top_flights = top_anomalous_flights(df)
    save_outputs(df, top_flights, summary)


if __name__ == "__main__":
    main()
