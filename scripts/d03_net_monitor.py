"""D03 local connection monitor: records every attempt of the Streamlit process to reach the weather service.

No real request is ever sent. Inside the process that runs the dashboard (see d03_run_dashboard.py) this module
wraps socket.getaddrinfo / connect / connect_ex. Anything that is not this machine (loopback, or the database
host named in DB_HOST) is written to evidence/d03_net_attempts.log as one JSON line and then REFUSED.

Classes of destination:
  weather  host is open-meteo.com or a sub-domain (api.*, geocoding-api.*)  -> counted as weather-service attempts
  other    any other non-local host (for example a Streamlit telemetry call) -> logged and counted separately
  local    loopback / unix sockets / DB_HOST                                  -> untouched, not logged

A "probe" (one deliberate lookup of api.open-meteo.com made by the launcher at start-up) proves that the monitor
is live. It is written to the log but never counted.
"""
import errno
import ipaddress
import json
import socket
import threading
import time
from pathlib import Path

WEATHER_SUFFIXES = ("open-meteo.com",)
PROBE_HOST = "api.open-meteo.com"


def host_kind(host, allowed=()):
    """'local' | 'weather' | 'other' for a host name or IP literal."""
    if isinstance(host, bytes):
        host = host.decode("ascii", "ignore")
    h = (host or "").strip().lower().rstrip(".")
    if not h or h == "localhost" or h in {a.lower() for a in allowed if a}:
        return "local"
    try:
        return "local" if ipaddress.ip_address(h).is_loopback else "other"
    except ValueError:
        pass
    if any(h == s or h.endswith("." + s) for s in WEATHER_SUFFIXES):
        return "weather"
    return "other"


def summarize(path):
    """Counts read back from the log. attempts exclude the start marker and the probe."""
    out = {"started": False, "probe_seen": False, "weather": 0, "other": 0}
    path = Path(path)
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if row["kind"] == "start":
            out["started"] = True
        elif row.get("probe"):
            out["probe_seen"] = True
        elif row["class"] in ("weather", "other"):
            out[row["class"]] += 1
    return out


class Monitor:
    def __init__(self, log_path, allowed_hosts=()):
        self.log_path = Path(log_path)
        self.allowed = tuple(h for h in allowed_hosts if h)
        self._lock = threading.Lock()
        self._local = threading.local()
        self._installed = False

    def _write(self, **row):
        row.update(epoch=time.time(), time=time.strftime("%Y-%m-%d %H:%M:%S"))
        with self._lock, self.log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")

    def reset(self):
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self.log_path.write_text("", encoding="utf-8")
        self._write(kind="start", host="", port=None, **{"class": "local"})

    def _attempt(self, kind, host, port):
        cls = host_kind(host, self.allowed)
        if cls == "local":
            return False
        self._write(kind=kind, host=str(host), port=port, probe=bool(getattr(self._local, "probe", False)),
                    **{"class": cls})
        return True

    def install(self):
        if self._installed:
            return
        orig_gai, orig_conn, orig_ex = socket.getaddrinfo, socket.socket.connect, socket.socket.connect_ex
        me = self

        def getaddrinfo(host, port, *a, **k):
            if me._attempt("dns", host, port):
                raise socket.gaierror(socket.EAI_NONAME, "blocked by the D03 monitor (no real request)")
            return orig_gai(host, port, *a, **k)

        def connect(sock, address):
            if isinstance(address, tuple) and me._attempt("connect", address[0], address[1] if len(address) > 1 else None):
                raise ConnectionRefusedError(errno.ECONNREFUSED, "blocked by the D03 monitor (no real request)")
            return orig_conn(sock, address)

        def connect_ex(sock, address):
            if isinstance(address, tuple) and me._attempt("connect", address[0], address[1] if len(address) > 1 else None):
                return errno.ECONNREFUSED
            return orig_ex(sock, address)

        socket.getaddrinfo, socket.socket.connect, socket.socket.connect_ex = getaddrinfo, connect, connect_ex
        self._installed = True

    def probe(self):
        """One deliberate lookup of the weather host, logged but not counted: shows the monitor is live."""
        self._local.probe = True
        try:
            socket.getaddrinfo(PROBE_HOST, 443)
        except OSError:
            pass
        finally:
            self._local.probe = False
