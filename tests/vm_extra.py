"""Mod tablosu dışındaki uçtan uca denemeler (root, vm_setup.sh sonrası)."""
import socket
import ssl
import time
from dataclasses import replace
from pathlib import Path

from vm_test import V4, V6, cfg, fetch, sh, use


def check(name, ok, detail=""):
    print(f"{'TAMAM ' if ok else 'HATA  '} {name} {detail}", flush=True)


def dpi(mode):
    Path("/tmp/dpi_mode").write_text(mode)


def preset(name, **changes):
    use(replace(cfg.with_preset(cfg.default_settings(), name), **changes))


def big_hello(ip=V4):
    """Güncel tarayıcılardaki gibi iki pakete yayılan ClientHello."""
    context = ssl.create_default_context()
    context.set_alpn_protocols(["http/1.1"] + [f"deneme-{i:03}-" + "x" * 60 for i in range(25)])
    try:
        with socket.create_connection((ip, 443), 6) as raw, \
                context.wrap_socket(raw, server_hostname="engelli.test") as tls:
            return True, tls.version()
    except OSError as error:
        return False, str(error)


dpi("arama")
sh("systemctl", "stop", "pardusdpi")
check("kapalıyken izinli site süresi", *fetch("serbest.test"))
check("kapalıyken engelli site engelleniyor", not fetch()[0])
preset("guclu")
check("açıkken izinli site süresi", *fetch("serbest.test"))
for ip in (V4, V6):
    check(f"iki paketlik ClientHello {ip}", *big_hello(ip))
check("büyük indirme HTTPS", *fetch(path="/buyuk"))
check("büyük indirme HTTP", *fetch(scheme="http", path="/buyuk"))
Path("/tmp/govde").write_bytes(b"y" * 2_000_000)
check("büyük yükleme HTTP", *fetch(scheme="http", extra=("--data-binary", "@/tmp/govde", "-H", "Expect:")))

dns = sh("getent", "ahostsv4", "engelli.test").stdout.split()[:1]
check("DNS yönlendirme (doğru yanıt)", dns == [V4], str(dns))
udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
udp.connect((V4, 443))
udp.settimeout(2)
try:
    udp.send(b"quic")
    udp.recv(10)
    check("QUIC reddi", False)
except OSError as error:
    check("QUIC reddi", isinstance(error, (PermissionError, ConnectionRefusedError)), repr(error))
result = sh("pardusdpi", "test", "https://engelli.test/sayfa")
check("pardusdpi test", result.returncode == 0, result.stdout.strip())

preset("guclu", extra_ports=[8443])
check("ek port 8443", *fetch(port=8443))
preset("guclu", blacklist=True, hosts=["baska.test"])
check("listede olmayan siteye dokunulmuyor", not fetch()[0])
preset("guclu", blacklist=True, hosts=["engelli.test"])
check("listedeki site açılıyor", *fetch())
dpi("paket")
for nowait in (True, False):
    preset("guclu", http_persistent_frag=2, http_persistent_nowait=nowait)
    again = ("--resolve", f"engelli.test:80:{V4}", "http://engelli.test/iki")
    check(f"aynı bağlantıda ikinci HTTP isteği (-k, -n={nowait})", *fetch(scheme="http", extra=("-o", "/dev/null", *again)))
dpi("pasif")
sh("systemctl", "stop", "pardusdpi")
check("pasif DPI kapalıyken kesiyor", not fetch()[0])
use(replace(cfg.default_settings(), **vars(cfg.Settings(preset="ozel", block_passive=True))))
check("-p pasif DPI'yi aşıyor", *fetch())

preset("guclu")
sh("systemctl", "kill", "-s", "KILL", "pardusdpi")
time.sleep(0.3)
check("çökme anında internet sürüyor", *fetch("serbest.test"))
time.sleep(12)
check("çökmeden sonra kendini başlatıyor", sh("systemctl", "is-active", "pardusdpi").stdout.strip() == "active")
sh("systemctl", "stop", "pardusdpi")
check("durunca kurallar kalkıyor", "pardusdpi" not in sh("nft", "list", "tables").stdout)
errors = sh("journalctl", "-u", "pardusdpi", "--no-pager", "-o", "cat", "-g", "değiştirilemedi|Hata|Traceback").stdout
check("günlükte hata yok", "-- No entries" in errors or not errors.strip(), errors[:300])
