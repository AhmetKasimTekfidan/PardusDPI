"""Canlı istatistikler. Yalnızca bellekte tutulur, diske yazılmaz.

Servis bunları yerel bir sokette sunar. Site adlarını herkes değil, yalnızca
bağlantıyı açan kullanıcı (ve root) görebilir.
"""
import json
import os
import socket
import struct
import subprocess
import sys
import threading
import time
from collections import OrderedDict

SOCKET_PATH = "/run/pardusdpi/stats.sock"
MAX_SITES = 300
MAX_FLOWS = 4096
ANSWER_TIMEOUT = 6
UNKNOWN = "(adı okunamadı)"
TOTALS = ("connections", "pieces", "fakes", "untouched", "passive")


class RecentItems(OrderedDict):
    """Sınırlı boyutlu tablo; en eski kayıt silinir."""

    def __init__(self, limit=MAX_FLOWS):
        super().__init__()
        self.limit = limit

    def __setitem__(self, key, value):
        super().__setitem__(key, value)
        self.move_to_end(key)
        if len(self) > self.limit:
            self.popitem(last=False)


class Stats:
    def __init__(self, clock=time.monotonic):
        self.clock, self.lock = clock, threading.Lock()
        self.started = clock()
        self.totals = dict.fromkeys(TOTALS, 0)
        self.sites = RecentItems(MAX_SITES)
        self.flows = RecentItems()  # bağlantı -> [site, başlangıç, yanıtlandı mı]

    def request(self, flow, uid, host, protocol, pieces, fakes, touched=True):
        """Bir bağlantının ilk isteği (veya yeniden iletimi) işlendi."""
        with self.lock:
            known = self.flows.get(flow)
            if known:
                site = known[0]
            else:
                key = (uid, host or UNKNOWN)
                site = self.sites.get(key) or dict(
                    host=key[1], connections=0, pieces=0, fakes=0, ms=0)
                site.update(protocol=protocol, touched=touched, status="bekliyor", last=self.clock())
                site["connections"] += 1
                self.sites[key] = site
                self.flows[flow] = [site, self.clock(), False]
                self.totals["connections"] += 1
                self.totals["untouched"] += not touched
            for name, value in (("pieces", pieces), ("fakes", fakes)):
                site[name] += value
                self.totals[name] += value

    def knows(self, flow):
        return flow in self.flows

    def forget(self, flow):
        with self.lock:
            self.flows.pop(flow, None)

    def reply(self, flow, success):
        """Sunucudan gelen ilk yanıt: veri (başarılı) veya bağlantı kesme."""
        with self.lock:
            known = self.flows.get(flow)
            if known and not known[2]:
                known[2] = True
                known[0]["status"] = "yanitladi" if success else "kesildi"
                if success:
                    known[0]["ms"] = round((self.clock() - known[1]) * 1000)

    def passive_drop(self):
        with self.lock:
            self.totals["passive"] += 1

    def snapshot(self, uid):
        now = self.clock()
        with self.lock:
            sites = []
            for (owner, _), site in self.sites.items():
                if uid not in (0, owner):
                    continue
                item = dict(site, age=round(now - site["last"]))
                del item["last"]
                if item["status"] == "bekliyor" and item["age"] >= ANSWER_TIMEOUT:
                    item["status"] = "yanitsiz"
                sites.append(item)
            return dict(uptime=round(now - self.started), totals=dict(self.totals), sites=sites)


def firewall_counters():
    """DNS yönlendirme ve QUIC engelleme sayıları nftables'ta tutulur."""
    counters = {"dns": 0, "quic": 0}
    try:
        result = subprocess.run(["nft", "-j", "list", "counters", "table", "inet", "pardusdpi"],
                                capture_output=True, text=True, timeout=3)
        for item in json.loads(result.stdout or "{}").get("nftables", []):
            if "counter" in item:
                counters[item["counter"]["name"]] = item["counter"]["packets"]
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired):
        pass  # sayaçlar isteğe bağlıdır, izleme onlarsız da sürer
    return counters


def serve(stats, path=SOCKET_PATH):
    """Her bağlanana güncel durumu JSON olarak gönderir (arka plan iş parçacığı)."""
    if os.path.exists(path):
        os.unlink(path)
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(path)
    os.chmod(path, 0o666)
    server.listen(8)

    def loop():
        while True:
            client, _ = server.accept()
            with client:
                try:
                    client.settimeout(1)
                    credentials = client.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
                    data = stats.snapshot(struct.unpack("3i", credentials)[1])
                    data["totals"].update(firewall_counters())
                    client.sendall(json.dumps(data).encode())
                except OSError as error:
                    print(f"İstatistik gönderilemedi: {error}", file=sys.stderr)
    threading.Thread(target=loop, daemon=True).start()


def read(path=SOCKET_PATH):
    """Servisin güncel durumu; servis kapalıysa None."""
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(4)
            client.connect(path)
            chunks = iter(lambda: client.recv(65536), b"")
            return json.loads(b"".join(chunks))
    except (OSError, ValueError):
        return None
