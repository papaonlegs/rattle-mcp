"""Runs an MCP stdio server and records every line in both directions.

usage: python tee.py TRANSCRIPT SERVER [ARGS...]

The client talks to this process; it passes bytes through unchanged and appends
"-> " (client to server) and "<- " (server to client) lines to TRANSCRIPT.
"""

import subprocess
import sys
import threading

transcript_path, *command = sys.argv[1:]
log = open(transcript_path, "a", encoding="utf-8")
lock = threading.Lock()
server = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE)


def record(arrow: str, line: bytes) -> None:
    with lock:
        log.write(arrow + line.decode("utf-8", "replace").rstrip("\n") + "\n")
        log.flush()


def upstream() -> None:
    for line in sys.stdin.buffer:
        record("-> ", line)
        server.stdin.write(line)
        server.stdin.flush()
    server.stdin.close()


threading.Thread(target=upstream, daemon=True).start()
for line in server.stdout:
    record("<- ", line)
    sys.stdout.buffer.write(line)
    sys.stdout.buffer.flush()
code = server.wait()
record("## ", f"server exited with status {code}".encode())
sys.exit(code)
