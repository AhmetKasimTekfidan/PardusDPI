"""PardusDPI .deb paketini üretir. dpkg gerektirmez, her işletim sisteminde çalışır."""
import io
import tarfile
import time
from pathlib import Path

from pardusdpi import VERSION

ROOT = Path(__file__).parent
FILES = {
    "usr/bin/pardusdpi": ("data/pardusdpi", 0o755),
    "usr/bin/pardusdpi-gui": ("data/pardusdpi-gui", 0o755),
    "lib/systemd/system/pardusdpi.service": ("data/pardusdpi.service", 0o644),
    "usr/share/applications/pardusdpi.desktop": ("data/pardusdpi.desktop", 0o644),
    **{f"usr/share/icons/hicolor/{size}x{size}/apps/pardusdpi.png": (f"data/icons/{size}.png", 0o644)
       for size in (32, 48, 64, 128, 256)},
    "usr/share/polkit-1/actions/tr.org.pardusdpi.policy": ("data/tr.org.pardusdpi.policy", 0o644),
    "usr/share/doc/pardusdpi/README.md": ("README.md", 0o644),
    **{f"usr/lib/pardusdpi/pardusdpi/{path.name}": (f"pardusdpi/{path.name}", 0o644)
       for path in sorted((ROOT / "pardusdpi").glob("*.py"))},
}

CONTROL = f"""Package: pardusdpi
Version: {VERSION}
Section: net
Priority: optional
Architecture: all
Depends: python3 (>= 3.9), python3-gi, python3-gi-cairo, gir1.2-gtk-3.0, librsvg2-common,\n adwaita-icon-theme, nftables, adduser, systemd, pkexec | policykit-1
Maintainer: PardusDPI <root@localhost>
Description: Pardus icin GoodbyeDPI yontemlerini sunan DPI araci
 Giden HTTP/HTTPS baglantilarinin ilk paketlerini parcalar, sahte paketler
 gonderir ve DNS sorgularini yonlendirir. Grafik arayuzu vardir.
"""

POSTINST = """#!/bin/sh
set -e
if [ "$1" = configure ]; then
    if ! getent passwd pardusdpi >/dev/null; then
        adduser --system --group --no-create-home --home /nonexistent pardusdpi
    fi
    if [ -d /run/systemd/system ]; then
        systemctl daemon-reload
        if [ -z "$2" ]; then
            # Ilk kurulum: hemen ve her acilista calissin.
            systemctl enable --now pardusdpi.service || true
        else
            systemctl try-restart pardusdpi.service || true
        fi
    fi
fi
"""

PRERM = """#!/bin/sh
set -e
if [ "$1" = remove ] && [ -d /run/systemd/system ]; then
    systemctl disable --now pardusdpi.service || true
fi
if [ "$1" = remove ] || [ "$1" = upgrade ]; then
    rm -rf /usr/lib/pardusdpi/pardusdpi/__pycache__
fi
"""

POSTRM = """#!/bin/sh
set -e
if [ "$1" = purge ]; then
    rm -rf /etc/pardusdpi
fi
if [ -d /run/systemd/system ]; then
    systemctl daemon-reload || true
fi
"""


def make_tar(entries):
    """entries: {yol: (içerik, izin)}; üst klasörler otomatik eklenir."""
    buffer = io.BytesIO()
    now = int(time.time())
    with tarfile.open(fileobj=buffer, mode="w:gz", format=tarfile.GNU_FORMAT) as tar:
        folders = {parent.as_posix() for name in entries for parent in Path(name).parents}
        for folder in sorted(folders):
            info = tarfile.TarInfo("./" if folder == "." else f"./{folder}/")
            info.type, info.mode, info.mtime = tarfile.DIRTYPE, 0o755, now
            info.uname = info.gname = "root"
            tar.addfile(info)
        for name, (content, mode) in entries.items():
            info = tarfile.TarInfo(f"./{name}")
            info.size, info.mode, info.mtime = len(content), mode, now
            info.uname = info.gname = "root"
            tar.addfile(info, io.BytesIO(content))
    return buffer.getvalue()


def unix_text(text):
    return text.replace("\r\n", "\n").encode("utf-8")


def read_source(path):
    return path.read_bytes() if path.suffix == ".png" else unix_text(path.read_text(encoding="utf-8"))


def make_ar(members):
    output = b"!<arch>\n"
    for name, content in members:
        output += f"{name:<16}{int(time.time()):<12}{0:<6}{0:<6}{'100644':<8}{len(content):<10}`\n".encode()
        output += content + (b"\n" if len(content) % 2 else b"")
    return output


def main():
    data = {target: (read_source(ROOT / source), mode)
            for target, (source, mode) in FILES.items()}
    control = {
        "control": (unix_text(CONTROL), 0o644),
        "postinst": (unix_text(POSTINST), 0o755),
        "prerm": (unix_text(PRERM), 0o755),
        "postrm": (unix_text(POSTRM), 0o755),
    }
    package = make_ar([("debian-binary", b"2.0\n"),
                       ("control.tar.gz", make_tar(control)),
                       ("data.tar.gz", make_tar(data))])
    target = ROOT / "dist" / f"pardusdpi_{VERSION}_all.deb"
    target.parent.mkdir(exist_ok=True)
    target.write_bytes(package)
    print(target)


if __name__ == "__main__":
    main()
