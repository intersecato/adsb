#!/usr/bin/env python3
"""
detector.py — Sistema di rilevamento di anomalie ADS-B

Monitora il flusso JSON di readsb (aircraft.json, aggiornato ogni secondo)
e segnala comportamenti cinematici incompatibili con la baseline derivata
nel Capitolo 6 su 16 giorni di traffico reale (6.376.422 osservazioni).

Utilizzo:
    python detector.py --input /path/to/file
    python detector.py --log alerts.csv
    python detector.py --batch --input snapshot.json
    python detector.py --help

Riferimenti consultati:
    - J. Sun, "The 1090 Megahertz Riddle", mode-s.org/1090mhz/
    - readsb, README-json.md: github.com/wiedehopf/readsb/blob/dev/README-json.md
    - M. Schäfer et al., "Bringing up OpenSky", IPSN 2014:
      s3.opensky-network.org/website-public-files/publications/ipsn2014.pdf
"""

import argparse
import csv
import json
import math
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional


class Thresholds:
    # Velocità al suolo [kt]
    # Massimo osservato nel traffico legittimo: 578 kt.
    # Soglia fissata a 600 kt per lasciare margine ai casi estremi.
    GS_MAX = 600.0

    # Quota barometrica [ft]
    # Massimo osservato: 49.025 ft (business jet).
    # Per aeromobili commerciali di linea: anomalia oltre 45.000 ft.
    ALT_MAX = 45_000.0
    ALT_MIN = 0.0

    # Tasso di variazione di quota [ft/min]
    BARO_RATE_MAX = 4_900.0

    # Angolo di rollio [gradi]
    # Massimo fisicamente compatibile con volo commerciale: ±60°.
    ROLL_MAX = 60.0

    # Accelerazione [kt/s]
    ACCEL_MAX = 4.50

    # Variazione minima di velocità [kt] richiesta per validare
    # il calcolo dell'accelerazione ed evitare falsi positivi dovuti
    # a jitter, quantizzazione od oscillazioni del ground speed ADS-B.
    ACCEL_MIN_DELTA_GS = 15.0

    # Posizione statica: numero minimo di aggiornamenti consecutivi
    # con posizione identica prima di emettere il flag.
    STATIC_POS_COUNT = 15

    # Intervallo massimo [s] tra due osservazioni consecutive perché
    # il calcolo dell'accelerazione abbia senso fisico.
    MAX_DT_ACCEL = 10.0

    # Intervallo massimo [s] per il controllo del salto geografico.
    MAX_DT_JUMP = 30.0


@dataclass
class TrackState:
    icao: str
    last_seen: float = 0.0
    last_pos_seen: float = 0.0
    last_gs: Optional[float] = None
    last_lat: Optional[float] = None
    last_lon: Optional[float] = None
    last_alt: Optional[float] = None

    static_pos_count: int = 0
    static_lat: Optional[float] = None
    static_lon: Optional[float] = None

    static_alerted: bool = False
    baro_alerted: bool = False
    last_baro_rate: Optional[float] = None


# ---------------------------------------------------------------------------
# Funzioni geografiche
# ---------------------------------------------------------------------------

def haversine_nm(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """
    Distanza in miglia nautiche tra due punti (lat/lon in gradi decimali)
    via formula di Haversine.
    """
    R_NM = 3440.065  # raggio terrestre in NM
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return 2 * R_NM * math.asin(math.sqrt(a))


# ---------------------------------------------------------------------------
# Motore di detection
# ---------------------------------------------------------------------------

def _check_gs(icao, flight, ts, gs) -> Optional[dict]:
    if gs > Thresholds.GS_MAX:
        return _alert(ts, icao, flight, "flag_gs", gs, Thresholds.GS_MAX,
                      f"Velocità al suolo {gs:.1f} kt > soglia {Thresholds.GS_MAX:.0f} kt")
    return None


def _check_alt(icao, flight, ts, alt) -> Optional[dict]:
    if alt > Thresholds.ALT_MAX:
        return _alert(ts, icao, flight, "flag_alt", alt, Thresholds.ALT_MAX,
                      f"Quota {alt:.0f} ft > {Thresholds.ALT_MAX:.0f} ft (limite commerciale)")
    if alt < Thresholds.ALT_MIN:
        return _alert(ts, icao, flight, "flag_alt", alt, Thresholds.ALT_MIN,
                      f"Quota negativa: {alt:.0f} ft")
    return None


def _check_baro_rate(icao, flight, ts, baro_r, state) -> Optional[dict]:
    if abs(baro_r) > Thresholds.BARO_RATE_MAX:
        if state.baro_alerted:
            return None
        state.baro_alerted = True
        state.last_baro_rate = baro_r
        return _alert(
            ts,
            icao,
            flight,
            "flag_baro",
            abs(baro_r),
            Thresholds.BARO_RATE_MAX,
            f"Variazione quota {baro_r:+.0f} fpm "
            f"(|val| > soglia {Thresholds.BARO_RATE_MAX:.0f} fpm)",
        )
    state.baro_alerted = False
    state.last_baro_rate = baro_r
    return None


def _check_roll(icao, flight, ts, roll) -> Optional[dict]:
    if abs(roll) > Thresholds.ROLL_MAX:
        return _alert(
            ts,
            icao,
            flight,
            "flag_roll",
            abs(roll),
            Thresholds.ROLL_MAX,
            f"Angolo di rollio {roll:+.1f}° fuori dall'inviluppo "
            f"commerciale (±{Thresholds.ROLL_MAX:.0f}°)",
        )
    return None


def _check_accel(icao, flight, ts, gs, last_gs, dt) -> Optional[dict]:
    delta_gs = gs - last_gs
    accel = abs(delta_gs) / dt
    if abs(delta_gs) < Thresholds.ACCEL_MIN_DELTA_GS:
        return None
    if accel > Thresholds.ACCEL_MAX:
        return _alert(
            ts,
            icao,
            flight,
            "flag_accel",
            accel,
            Thresholds.ACCEL_MAX,
            f"Accelerazione {accel:.2f} kt/s > soglia {Thresholds.ACCEL_MAX} kt/s, "
            f"Δgs={delta_gs:+.1f} kt in {dt:.1f}s",
        )
    return None


def _check_pos_jump(
    icao,
    flight,
    ts,
    lat,
    lon,
    last_lat,
    last_lon,
    dt,
    gs,
    seen_pos=None,
):
    dist_nm = haversine_nm(last_lat, last_lon, lat, lon)
    max_dist = Thresholds.GS_MAX * (dt / 3600.0) * 1.5
    if dist_nm > max_dist and dist_nm > 8.0:
        return _alert(
            ts,
            icao,
            flight,
            "flag_jump",
            dist_nm,
            max_dist,
            f"Salto geografico {dist_nm:.2f} NM in {dt:.1f}s "
            f"(max atteso {max_dist:.2f} NM a {Thresholds.GS_MAX:.0f} kt)",
        )
    return None


def _check_static_pos(
    icao,
    flight,
    ts,
    lat,
    lon,
    state: TrackState,
    seen_pos=None,
    rssi=None,
) -> Optional[dict]:
    if seen_pos is not None and seen_pos > 2:
        return None
    if rssi is not None and rssi < -20:
        return None

    if state.static_lat == lat and state.static_lon == lon:
        state.static_pos_count += 1
        if state.static_pos_count >= Thresholds.STATIC_POS_COUNT and not state.static_alerted:
            state.static_alerted = True
            return _alert(
                ts,
                icao,
                flight,
                "flag_static",
                state.static_pos_count,
                Thresholds.STATIC_POS_COUNT,
                f"Posizione ({lat:.5f}, {lon:.5f}) invariata "
                f"per {state.static_pos_count} aggiornamenti consecutivi",
            )
    else:
        state.static_pos_count = 1
        state.static_lat = lat
        state.static_lon = lon
        state.static_alerted = False
    return None


class AnomalyDetector:
    def __init__(self):
        self.tracks: dict[str, TrackState] = {}
        self.alert_count = 0

    def process_snapshot(self, data: dict) -> list[dict]:
        now = data.get("now", time.time())
        alerts = []
        for ac in data.get("aircraft", []):
            icao = ac.get("hex", "").upper()
            if not icao:
                continue
            alerts.extend(self._process_aircraft(icao, ac, now))
        return alerts

    # -----------------------------------------------------------------------
    # Elaborazione per aereo
    # -----------------------------------------------------------------------

    def _process_aircraft(self, icao: str, ac: dict, now: float) -> list[dict]:
        alerts = []

        if icao not in self.tracks:
            self.tracks[icao] = TrackState(icao=icao)
        state = self.tracks[icao]

        flight = ac.get("flight", "").strip() or None
        ts_iso = datetime.fromtimestamp(now, timezone.utc).isoformat()

        gs = _float(ac.get("gs"))
        alt = _float(ac.get("alt_baro"))
        lat = _float(ac.get("lat"))
        lon = _float(ac.get("lon"))
        baro_r = _float(ac.get("baro_rate"))
        roll = _float(ac.get("roll"))
        seen_pos = _float(ac.get("seen_pos"))
        rssi = _float(ac.get("rssi"))

        dt = now - state.last_seen if state.last_seen else None
        dt_pos = now - state.last_pos_seen if state.last_pos_seen else None

        if gs is not None:
            a = _check_gs(icao, flight, ts_iso, gs)
            if a:
                alerts.append(a)

        if alt is not None:
            a = _check_alt(icao, flight, ts_iso, alt)
            if a:
                alerts.append(a)

        if baro_r is not None:
            a = _check_baro_rate(icao, flight, ts_iso, baro_r, state)
            if a:
                alerts.append(a)

        if roll is not None:
            a = _check_roll(icao, flight, ts_iso, roll)
            if a:
                alerts.append(a)

        if dt is not None and dt > 0:

            if gs is not None and state.last_gs is not None:
                if dt <= Thresholds.MAX_DT_ACCEL:
                    a = _check_accel(icao, flight, ts_iso, gs, state.last_gs, dt)
                    if a:
                        alerts.append(a)

        if dt_pos is not None and dt_pos > 0:
            has_position_pair = (
                lat is not None
                and lon is not None
                and state.last_lat is not None
                and state.last_lon is not None
            )
            if has_position_pair:
                if dt_pos <= Thresholds.MAX_DT_JUMP:
                    a = _check_pos_jump(
                        icao,
                        flight,
                        ts_iso,
                        lat,
                        lon,
                        state.last_lat,
                        state.last_lon,
                        dt_pos,
                        gs,
                        seen_pos,
                    )
                    if a:
                        alerts.append(a)

        if lat is not None and lon is not None:
            a = _check_static_pos(icao, flight, ts_iso, lat, lon, state, seen_pos, rssi)
            if a:
                alerts.append(a)
            state.last_pos_seen = now

        state.last_seen = now
        if gs is not None:
            state.last_gs = gs
        if lat is not None:
            state.last_lat = lat
        if lon is not None:
            state.last_lon = lon
        if alt is not None:
            state.last_alt = alt

        return alerts


# ---------------------------------------------------------------------------
# Funzioni di utility
# ---------------------------------------------------------------------------

def _float(val) -> Optional[float]:
    if val is None or val == "":
        return None
    try:
        return float(val)
    except (ValueError, TypeError):
        return None


def _alert(ts, icao, flight, flag, value, threshold, detail) -> dict:
    return {
        "timestamp": ts,
        "icao": icao,
        "flight": flight or "",
        "flag": flag,
        "value": round(float(value), 4),
        "threshold": round(float(threshold), 4),
        "detail": detail,
    }


# ---------------------------------------------------------------------------
# Loop di monitoraggio
# ---------------------------------------------------------------------------

def monitor(input_path: str, log_path: Optional[str], interval: float = 1.0):
    detector = AnomalyDetector()
    p = Path(input_path)

    csv_file = None
    csv_writer = None
    if log_path:
        csv_file = open(log_path, "w", newline="", encoding="utf-8")
        fieldnames = ["timestamp", "icao", "flight", "flag", "value", "threshold", "detail"]
        csv_writer = csv.DictWriter(csv_file, fieldnames=fieldnames)
        csv_writer.writeheader()

    print(f"[detector] Avviato. Input: {input_path}", file=sys.stderr)
    if log_path:
        print(f"[detector] Log alert: {log_path}", file=sys.stderr)
    print(f"[detector] Soglie attive:", file=sys.stderr)
    print(f"           flag_gs     : gs > {Thresholds.GS_MAX} kt", file=sys.stderr)
    print(
        f"           flag_alt    : alt > {Thresholds.ALT_MAX} ft "
        f"o < {Thresholds.ALT_MIN} ft",
        file=sys.stderr,
    )
    print(
        f"           flag_baro   : |baro_rate| > {Thresholds.BARO_RATE_MAX} fpm",
        file=sys.stderr,
    )
    print(f"           flag_roll   : |roll| > {Thresholds.ROLL_MAX}°", file=sys.stderr)
    print(
        f"           flag_accel  : |Δgs/Δt| > {Thresholds.ACCEL_MAX} kt/s "
        f"(Δt ≤ {Thresholds.MAX_DT_ACCEL}s)",
        file=sys.stderr,
    )
    print(
        f"           flag_jump   : dist > gs*(Δt/3600)*1.5 NM "
        f"(Δt ≤ {Thresholds.MAX_DT_JUMP}s)",
        file=sys.stderr,
    )
    print(
        f"           flag_static : posizione invariata per "
        f"≥ {Thresholds.STATIC_POS_COUNT} tick",
        file=sys.stderr,
    )
    print("", file=sys.stderr)

    try:
        while True:
            try:
                with open(p, encoding="utf-8") as f:
                    data = json.load(f)
                alerts = detector.process_snapshot(data)
                for a in alerts:
                    detector.alert_count += 1
                    line = (
                        f"[ALERT #{detector.alert_count:05d}] "
                        f"{a['timestamp']}  {a['icao']:6s}  {a['flight']:8s}  "
                        f"{a['flag']:14s}  val={a['value']:<10}  "
                        f"thr={a['threshold']:<10}  {a['detail']}"
                    )
                    print(line)
                    if csv_writer:
                        csv_writer.writerow(a)
                        csv_file.flush()
            except FileNotFoundError:
                print(f"[detector] File non trovato: {input_path}", file=sys.stderr)
            except json.JSONDecodeError as e:
                print(f"[detector] JSON malformato: {e}", file=sys.stderr)
            except Exception as e:
                print(f"[detector] Errore: {e}", file=sys.stderr)
            time.sleep(interval)
    except KeyboardInterrupt:
        print(
            f"\n[detector] Arrestato. Alert totali emessi: {detector.alert_count}",
            file=sys.stderr,
        )
    finally:
        if csv_file:
            csv_file.close()


def run_batch(input_path: str, log_path: Optional[str]):
    detector = AnomalyDetector()
    with open(input_path, encoding="utf-8") as f:
        data = json.load(f)
    alerts = detector.process_snapshot(data)

    if not alerts:
        print("[batch] Nessuna anomalia rilevata.")
        return

    print(
        f"[batch] {len(alerts)} "
        f"anomal{'ia' if len(alerts) == 1 else 'ie'} rilevate:"
    )
    for a in alerts:
        print(
            f"  {a['timestamp']}  {a['icao']:6s}  {a['flight']:8s}  "
            f"{a['flag']:14s}  val={a['value']:<10}  {a['detail']}"
        )

    if log_path:
        with open(log_path, "w", newline="", encoding="utf-8") as f:
            fieldnames = [
                "timestamp",
                "icao",
                "flight",
                "flag",
                "value",
                "threshold",
                "detail",
            ]
            w = csv.DictWriter(f, fieldnames=fieldnames)
            w.writeheader()
            w.writerows(alerts)
        print(f"[batch] Alert salvati in {log_path}")


def main():
    parser = argparse.ArgumentParser(
        description="Rilevatore di anomalie ADS-B basato su baseline cinematica."
    )
    parser.add_argument(
        "--input",
        "-i",
        default="/run/readsb/aircraft.json",
        help="Percorso del file aircraft.json di readsb",
    )
    parser.add_argument(
        "--log",
        "-l",
        default=None,
        help="File CSV in cui salvare gli alert",
    )
    parser.add_argument(
        "--batch",
        "-b",
        action="store_true",
        help="Modalità batch: analizza un singolo snapshot e termina",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=1.0,
        help="Intervallo di polling in secondi",
    )
    args = parser.parse_args()

    if args.batch:
        run_batch(args.input, args.log)
    else:
        monitor(args.input, args.log, args.interval)


if __name__ == "__main__":
    main()
