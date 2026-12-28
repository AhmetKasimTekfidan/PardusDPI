"""Kurulu servisi DPI benzetimine karşı dener (root, vm_setup.sh sonrası)."""
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, "/usr/lib/pardusdpi")
from pardusdpi import settings as cfg  # noqa: E402

V4, V6 = "203.0.113.1", "2001:db8:2::1"


def sh(*command):
    return subprocess.run(command, capture_output=True, text=True)


def fetch(host="engelli.test", scheme="https", ip=V4, path="/", port=None, extra=()):
    port = port or (443 if scheme == "https" else 80)
    target = f"[{ip}]" if ":" in ip else ip
    result = sh("curl", "-sS", "--max-time", "6", "-w", "%{size_download} %{time_total}", "-o", "/dev/null",
                "--resolve", f"{host}:{port}:{target}", *extra, f"{scheme}://{host}:{port}{path}")
    return result.returncode == 0, result.stdout.strip() or result.stderr.strip()


def use(settings):
    cfg.save(settings)
    result = sh("systemctl", "restart", "pardusdpi")
    assert result.returncode == 0, sh("journalctl", "-u", "pardusdpi", "-n", "20", "--no-pager").stdout


def row(name):
    cells = []
    for mode in ("paket", "arama", "akis"):
        Path("/tmp/dpi_mode").write_text(mode)
        for scheme in ("https", "http"):
            for ip in (V4, V6):
                ok, detail = fetch(scheme=scheme, ip=ip)
                cells.append(f"{detail.split()[-1][:5]:>6}" if ok else "     -")
        ok, detail = fetch(host="serbest.test")
        cells.append("     +" if ok else " BOZUK")
    print(f"{name:<10}" + "".join(cells), flush=True)


if __name__ == "__main__":
    names = sys.argv[1:] or ["kapali", *cfg.PRESETS]
    print(" " * 10 + "".join(f"|{mode + ' DPI':<29}" for mode in ("paket", "arama", "akis")))
    print(f"{'mod':<10}" + "  tls4  tls6 http4 http6 izin."*3)
    for name in names:
        if name == "kapali":
            sh("systemctl", "stop", "pardusdpi")
        else:
            use(cfg.with_preset(cfg.default_settings(), name))
        time.sleep(0.5)
        row(name)
