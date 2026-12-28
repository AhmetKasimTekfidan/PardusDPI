"""Komut satırı ve servis girişi."""
import argparse
import http.client
import os
import socket
import ssl
import subprocess
import sys
import time

from . import VERSION, rules, settings as cfg

SERVICE = "pardusdpi"
TEST_TIMEOUT = 8
ROOT_COMMANDS = {"baslat", "durdur", "yenile", "ayarla", "sifirla", "bul", "rules-on", "rules-off"}


def systemctl(*args):
    return subprocess.run(["systemctl", *args]).returncode


def is_active():
    return systemctl("is-active", "--quiet", SERVICE) == 0


def notify_ready():
    """systemd'ye (Type=notify) motorun hazır olduğunu bildirir."""
    path = os.environ.get("NOTIFY_SOCKET")
    if path:
        path = "\0" + path[1:] if path.startswith("@") else path
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
            sock.sendto(b"READY=1", path)


def serve():
    from . import nfqueue, stats
    from .engine import Engine
    settings = cfg.load()
    live = stats.Stats()

    def ready():
        stats.serve(live)
        print(f"PardusDPI {VERSION} hazır (mod: {settings.preset})", flush=True)
        notify_ready()
    nfqueue.run(Engine(settings, live), ready)


# --- Site denemesi ---------------------------------------------------------

def clean_site(text):
    """'https://site.com/yol' gibi girdilerden yalnızca alan adını alır."""
    name = text.strip().split("://")[-1].split("/")[0].split(":")[0]
    return cfg.host_name(name)


def test_site(site):
    """Siteye sertifikası doğrulanan gerçek bir HTTPS isteği yapar: (başarılı mı, açıklama)"""
    started = time.monotonic()
    connection = http.client.HTTPSConnection(site, timeout=TEST_TIMEOUT)
    try:
        connection.request("GET", "/", headers={"User-Agent": "Mozilla/5.0", "Connection": "close"})
        status = connection.getresponse().status
        return True, f"açılıyor (HTTP {status}, {(time.monotonic() - started) * 1000:.0f} ms)"
    except socket.gaierror:
        return False, "adres çözülemedi (DNS engeli veya yanlış ad)"
    except ssl.SSLCertVerificationError:
        return False, "sahte sertifika geldi (engel sayfasına yönlendiriliyor olabilir)"
    except socket.timeout:
        return False, "zaman aşımı (engelleniyor olabilir)"
    except ConnectionResetError:
        return False, "bağlantı kesildi (engelleniyor olabilir)"
    except (OSError, http.client.HTTPException) as error:
        return False, f"bağlanılamadı ({error})"
    finally:
        connection.close()


def find_preset(site):
    """Modları sırayla dener, siteyi açan ilkini kalıcı yapar."""
    original, was_active = cfg.load(), is_active()
    found = False
    try:
        for name, (label, _) in cfg.PRESETS.items():
            cfg.save(cfg.with_preset(original, name))
            if systemctl("restart", SERVICE) != 0:
                print("Servis başlatılamadı: journalctl -u pardusdpi", file=sys.stderr)
                break
            found, message = test_site(site)
            print(f"{'✓' if found else '✗'} {label}: {message}", flush=True)
            if found:
                print(f"Seçilen yöntem: {label}")
                return systemctl("enable", "--quiet", SERVICE)
        print("Hiçbir yöntem işe yaramadı. Site IP adresinden engelli olabilir.")
        return 1
    finally:
        if not found:
            cfg.save(original)
            systemctl("restart" if was_active else "stop", SERVICE)


# --- Komutlar --------------------------------------------------------------

def configure(args):
    if args.json:
        chosen = cfg.from_json(sys.stdin.read())
    else:
        chosen = cfg.from_goodbyedpi_options(args)
        if chosen == cfg.Settings():
            raise ValueError("en az bir seçenek verin, örnek: sudo pardusdpi ayarla -9")
    cfg.save(chosen)
    return systemctl("restart", SERVICE) if is_active() else 0


def build_parser():
    parser = argparse.ArgumentParser(prog="pardusdpi", description="Pardus için DPI aracı")
    parser.add_argument("--version", action="version", version=VERSION)
    commands = parser.add_subparsers(dest="command", required=True, metavar="komut")
    commands.add_parser("baslat", help="şimdi ve her açılışta çalıştır")
    commands.add_parser("durdur", help="durdur, açılışta da çalıştırma")
    commands.add_parser("yenile", help="servisi yeniden başlat")
    commands.add_parser("durum", help="servis durumunu göster")
    commands.add_parser("test", help="bir sitenin açılıp açılmadığını dene").add_argument("site")
    commands.add_parser("bul", help="siteyi açan yöntemi bul ve kaydet").add_argument("site")
    chosen = commands.add_parser("ayarla", help="GoodbyeDPI seçenekleriyle ayarla (ör. -9)")
    chosen.add_argument("--json", action="store_true", help=argparse.SUPPRESS)
    cfg.add_goodbyedpi_options(chosen)
    commands.add_parser("sifirla", help="varsayılan Türkiye ayarlarına dön")
    commands.add_parser("goster", help="geçerli ayarları yazdır")
    commands.add_parser("kurallar", help="ağ kurallarını yazdır")
    for internal in ("serve", "rules-on", "rules-off"):
        commands.add_parser(internal)
    return parser


def run(args):
    command = args.command
    if command == "baslat":
        return systemctl("enable", "--now", SERVICE)
    if command == "durdur":
        return systemctl("disable", "--now", SERVICE)
    if command == "yenile":
        return systemctl("restart", SERVICE)
    if command == "durum":
        return systemctl("status", "--no-pager", SERVICE)
    if command == "test":
        site = clean_site(args.site)
        success, message = test_site(site)
        print(f"{site}: {message}")
        return 0 if success else 1
    if command == "bul":
        return find_preset(clean_site(args.site))
    if command == "ayarla":
        return configure(args)
    if command == "sifirla":
        cfg.save(cfg.default_settings())
        return systemctl("restart", SERVICE) if is_active() else 0
    if command == "goster":
        print(cfg.to_json(cfg.load()), end="")
    elif command == "kurallar":
        print(rules.build(cfg.load()), end="")
    elif command == "rules-on":
        rules.apply(rules.build(cfg.load()))
        rules.flush_dns_cache()
    elif command == "rules-off":
        rules.apply(rules.REMOVE)
        rules.flush_dns_cache()
    elif command == "serve":
        serve()
    return 0


def main(argv=None):
    args = build_parser().parse_args(argv)
    if args.command in ROOT_COMMANDS and os.geteuid() != 0:
        print(f"Yönetici yetkisi gerekli: sudo pardusdpi {args.command}", file=sys.stderr)
        return 1
    try:
        return run(args)
    except KeyboardInterrupt:
        return 130
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        print(f"Hata: {error}", file=sys.stderr)
        return 1
