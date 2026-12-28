"""Arayüz için saniyelik ölçümler: servis istatistikleri ve ağ hızı."""
import threading
import time
from collections import deque
from pathlib import Path

from . import stats

HISTORY = 300  # saniye
SERIES = ("network", "connections", "pieces", "fakes", "dns")


def network_bytes(text=None):
    """Sanal olmayan ağ kartlarının toplam (indirilen, gönderilen) baytı."""
    received = sent = 0
    for line in (text or Path("/proc/net/dev").read_text()).splitlines()[2:]:
        name, _, values = line.partition(":")
        if name.strip().startswith(("lo", "veth", "docker", "br-", "virbr", "tun", "tap", "wg")):
            continue
        fields = values.split()
        received, sent = received + int(fields[0]), sent + int(fields[8])
    return received, sent


class Monitor:
    """Her saniye ölçüm yapar ve callback'i arka plan iş parçacığından çağırır."""

    def __init__(self, callback, interval=1.0):
        self.callback, self.interval = callback, interval
        self.paused = False
        self.history = {name: deque([0] * HISTORY, HISTORY) for name in SERIES}
        self.rates = dict.fromkeys((*SERIES, "download", "upload"), 0)
        self.state = None
        self.previous = None
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        while True:
            if not self.paused:
                self.sample(time.monotonic(), network_bytes(), stats.read())
                self.callback()
            time.sleep(self.interval)

    def sample(self, now, network, state):
        totals = state["totals"] if state else {}
        if self.previous:
            before, old_network, old_totals = self.previous
            seconds = max(now - before, 0.1)
            # Servis yeniden başlayınca sayaçlar sıfırlanır; eksi hız gösterilmez.
            rate = lambda new, old: max(new - old, 0) / seconds
            self.rates["download"] = rate(network[0], old_network[0])
            self.rates["upload"] = rate(network[1], old_network[1])
            self.rates["network"] = self.rates["download"] + self.rates["upload"]
            for name in SERIES[1:]:
                self.rates[name] = rate(totals.get(name, 0), old_totals.get(name, totals.get(name, 0)))
        for name in SERIES:
            self.history[name].append(self.rates[name])
        self.state, self.previous = state, (now, network, totals)
