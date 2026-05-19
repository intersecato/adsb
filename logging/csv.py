import json, csv, time
from datetime import datetime, timezone

INPUT  = "/run/readsb/aircraft.json"
OUTPUT = "/home/console/analysis/adsb_log.csv"

FIELDS = [
    "timestamp", "hex", "type", "flight", "r", "t",
    "lat", "lon", "seen_pos", "nic", "rc",
    "alt_baro", "alt_geom", "gs", "ias", "tas", "mach",
    "track", "track_rate", "calc_track", "roll",
    "mag_heading", "true_heading", "baro_rate", "geom_rate",
    "nav_altitude_mcp", "nav_heading", "nav_qnh",
    "wd", "ws", "oat", "tat",
    "squawk", "emergency", "alert", "spi", "version", "category",
    "nac_p", "nac_v", "sil", "sil_type", "gva", "sda", "nic_baro",
    "r_dst", "r_dir", "rssi", "messages", "seen",
]

with open(OUTPUT, "a", newline="") as f:
    writer = csv.writer(f)
    writer.writerow(FIELDS)
    while True:
        try:
            with open(INPUT) as j:
                data = json.load(j)
            ts = datetime.fromtimestamp(data["now"], timezone.utc).isoformat()
            for ac in data.get("aircraft", []):
                if ac.get("seen", 99) < 15:
                    writer.writerow([ts] + [ac.get(k, "") for k in FIELDS[1:]])
            f.flush()
        except Exception as e:
            print(f"[{datetime.utcnow().isoformat()}] Errore: {e}")
        time.sleep(1)