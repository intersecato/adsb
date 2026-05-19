import socket
from datetime import datetime, timezone


HOST, PORT = "localhost", 30002
OUTPUT = "/home/console/analysis/raw_log.txt"


with socket.create_connection((HOST, PORT)) as s, open(OUTPUT, "a") as f:
    buf = b""

    while True:
        buf += s.recv(4096)

        while b"\n" in buf:
            line, buf = buf.split(b"\n", 1)
            ts = datetime.now(timezone.utc).isoformat()
            f.write(f"{ts} {line.decode(errors='replace').strip()}\n")
            f.flush()
