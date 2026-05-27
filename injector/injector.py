#!/usr/bin/env python3
"""
Generatore minimale di messaggi Mode-S / ADS-B per test locali.

Lo script invia su socket Beast/raw una sequenza coerente di messaggi:
identificazione, squawk, posizione pari/dispari e velocità. L'obiettivo è
alimentare una pipeline readsb/dump1090 in ambiente controllato, senza
pretendere di sostituire una libreria completa di encoding Mode-S.

Riferimenti consultati:
- J. Sun, "The 1090 Megahertz Riddle", mode-s.org/1090mhz/
- pyModeS documentation: mode-s.org/pymodes/
- ICAO Doc 9871, Technical Provisions for Mode S Services and Extended Squitter.
"""

import argparse
import math
import socket
import struct
import time


CRC_GENERATOR = 0xFFF409

AIRCRAFT_TYPES = {
    "UNKNOWN": (1, 0),
    "SURFACE": (2, 1),
    "GLIDER": (3, 1),
    "BALLOON": (3, 2),
    "PARACHUTE": (3, 3),
    "HANG_GLIDER": (3, 4),
    "ULTRALIGHT": (3, 5),
    "UAV": (3, 6),
    "SPACECRAFT": (3, 7),
    "LIGHT": (4, 1),
    "MEDIUM1": (4, 2),
    "MEDIUM2": (4, 3),
    "HIGH_VORTEX": (4, 4),
    "HEAVY": (4, 5),
    "HIGH_PERF": (4, 6),
    "ROTORCRAFT": (4, 7),
}

AIRCRAFT = {
    "icao": "789233",
    "callsign": "TEST123",
    "squawk": "2000",
    "aircraft_type": "HEAVY",
    "altitude_ft": 35_000,
    "lat": 45.7959,
    "lon": 9.8783,
    "speed_kt": 450,
    "heading_deg": 90,
    "vert_rate_fpm": 0,
}


def crc(data: bytes) -> int:
    """CRC Mode-S a 24 bit."""
    value = 0
    for byte in data:
        value ^= byte << 16
        for _ in range(8):
            value <<= 1
            if value & 0x1000000:
                value ^= CRC_GENERATOR
    return value & 0xFFFFFF


def append_crc(data: bytes) -> bytes:
    return data + crc(data).to_bytes(3, "big")


def icao_bytes(icao: str) -> bytes:
    return bytes.fromhex(icao.zfill(6))


def callsign_bits(callsign: str) -> list[int]:
    charset = "@ABCDEFGHIJKLMNOPQRSTUVWXYZ[\\]^_ !\"#$%&'()*+,-./0123456789:;<=>?"
    bits = 0

    for char in callsign.upper().ljust(8)[:8]:
        index = charset.find(char)
        bits = (bits << 6) | (index if index >= 0 else 32)
    return [(bits >> (i * 8)) & 0xFF for i in range(5, -1, -1)]


def encode_squawk(squawk: str) -> int:
    a, b, c, d = map(int, squawk.zfill(4))
    code = 0
    code |= ((c >> 2) & 1) << 12
    code |= ((a >> 2) & 1) << 11
    code |= ((b >> 2) & 1) << 10
    code |= ((d >> 2) & 1) << 9
    code |= ((c >> 1) & 1) << 8
    code |= ((a >> 1) & 1) << 7
    code |= ((b >> 1) & 1) << 6
    code |= ((d >> 1) & 1) << 5
    code |= ((c >> 0) & 1) << 4
    code |= ((a >> 0) & 1) << 3
    code |= ((b >> 0) & 1) << 2
    code |= ((d >> 0) & 1) << 1
    return code & 0x1FFF


def nl(lat: float) -> int:
    """Numero di zone CPR in longitudine alla latitudine indicata."""
    if abs(lat) >= 87:
        return 1
    if lat == 0:
        return 59
    a = 1 - math.cos(math.pi / 30)
    b = math.cos(math.radians(abs(lat))) ** 2
    return int(2 * math.pi / math.acos(1 - a / b))


def cpr_encode(lat: float, lon: float, odd: bool) -> tuple[int, int]:
    d_lat = 360 / (60 - int(odd))
    lat_cpr = int(((lat / d_lat) % 1) * 131_072 + 0.5) & 0x1FFFF

    zones = nl(lat) - int(odd)
    d_lon = 360 / zones if zones > 0 else 360
    lon_cpr = int(((lon / d_lon) % 1) * 131_072 + 0.5) & 0x1FFFF
    return lat_cpr, lon_cpr


def encode_altitude(altitude_ft: int) -> int:
    n = max(0, min(int((altitude_ft + 1_013) / 25), 0xFFF))
    encoded = (n & 0xFE0) << 1
    encoded |= 0x10
    encoded |= n & 0x01F
    return encoded & 0xFFF


def build_identification(ac: dict) -> str:
    tc, ca = AIRCRAFT_TYPES[ac["aircraft_type"].upper()]
    header = bytes([0x8D]) + icao_bytes(ac["icao"])
    me = bytes([((tc & 0x1F) << 3) | (ca & 0x07)] + callsign_bits(ac["callsign"]))
    return append_crc(header + me).hex().upper()


def build_position(ac: dict, odd: bool) -> str:
    altitude = encode_altitude(ac["altitude_ft"])
    lat_cpr, lon_cpr = cpr_encode(ac["lat"], ac["lon"], odd)

    me_bits = 0
    me_bits |= 11 << 51
    me_bits |= altitude << 36
    me_bits |= int(odd) << 34
    me_bits |= lat_cpr << 17
    me_bits |= lon_cpr

    header = bytes([0x8D]) + icao_bytes(ac["icao"])
    me = struct.pack(">Q", me_bits)[1:]
    return append_crc(header + me).hex().upper()


def build_velocity(ac: dict) -> str:
    heading = math.radians(ac["heading_deg"])
    v_ew = ac["speed_kt"] * math.sin(heading)
    v_ns = ac["speed_kt"] * math.cos(heading)
    vertical_rate = ac.get("vert_rate_fpm", 0)

    me_bits = 0
    me_bits |= 19 << 51
    me_bits |= 1 << 48
    me_bits |= 1 << 43
    me_bits |= int(v_ew < 0) << 42
    me_bits |= min(int(abs(v_ew) + 1), 1023) << 32
    me_bits |= int(v_ns < 0) << 31
    me_bits |= min(int(abs(v_ns) + 1), 1023) << 21
    me_bits |= int(vertical_rate < 0) << 19
    me_bits |= min(int(abs(vertical_rate) / 64) + 1, 511) << 10

    header = bytes([0x8D]) + icao_bytes(ac["icao"])
    me = struct.pack(">Q", me_bits)[1:]
    return append_crc(header + me).hex().upper()


def build_squawk(ac: dict) -> str:
    df = 5
    fs = 0
    dr = 0
    um = 0
    squawk = encode_squawk(ac["squawk"])

    data_bits = 0
    data_bits |= (df & 0x1F) << 27
    data_bits |= (fs & 0x07) << 24
    data_bits |= (dr & 0x1F) << 19
    data_bits |= (um & 0x3F) << 13
    data_bits |= squawk & 0x1FFF

    data = data_bits.to_bytes(4, "big")
    parity = crc(data) ^ int(ac["icao"], 16)
    return (data + parity.to_bytes(3, "big")).hex().upper()


def send(sock: socket.socket, message: str) -> None:
    frame = f"*{message};\n"
    sock.sendall(frame.encode())
    print(frame.strip())


def inject(sock: socket.socket, ac: dict) -> None:
    messages = [
        build_identification(ac),
        build_squawk(ac),
        build_position(ac, odd=False),
        build_position(ac, odd=True),
        build_velocity(ac),
    ]

    for message in messages:
        send(sock, message)
        time.sleep(0.1)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Invia una sequenza ADS-B sintetica a un socket raw."
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=30001)
    parser.add_argument("--interval", type=float, default=1.0)
    parser.add_argument("--loops", type=int, default=0)
    return parser.parse_args()


def main() -> None:
    args = parse_args()

    with socket.create_connection((args.host, args.port)) as sock:
        loop = 0
        while args.loops == 0 or loop < args.loops:
            loop += 1
            print(f"\n=== Ciclo {loop} ===")
            inject(sock, AIRCRAFT)
            time.sleep(args.interval)


if __name__ == "__main__":
    main()
