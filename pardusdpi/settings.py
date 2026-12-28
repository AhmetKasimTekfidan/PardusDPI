"""Ayarlar, hazır modlar ve GoodbyeDPI ile uyumlu komut satırı seçenekleri."""
import argparse
import ipaddress
import json
import os
from dataclasses import asdict, dataclass, field, fields, replace
from pathlib import Path

CONFIG_PATH = Path("/etc/pardusdpi/config.json")
MAX_FAKE_SIZE = 1200


@dataclass
class Settings:
    preset: str = "ozel"

    # Pasif DPI ve QUIC
    block_passive: bool = False
    ip_ids: list = field(default_factory=list)
    block_quic: bool = False

    # HTTP başlık oyunları
    host_replace: bool = False
    host_remove_space: bool = False
    host_mix_case: bool = False
    additional_space: bool = False
    http_all_ports: bool = False

    # Parçalama (0 = kapalı)
    http_frag: int = 0
    http_persistent_frag: int = 0
    http_persistent_nowait: bool = False
    https_frag: int = 0
    frag_by_sni: bool = False
    split_name: bool = False  # GoodbyeDPI'de yok: site adını ortasından böler
    native_frag: bool = False
    reverse_frag: bool = False
    max_payload: int = 0

    # Sahte paketler
    set_ttl: int = 0
    auto_ttl: bool = False
    auto_ttl_a1: int = 1
    auto_ttl_a2: int = 4
    auto_ttl_max: int = 10
    min_ttl: int = 0
    wrong_checksum: bool = False
    wrong_seq: bool = False
    fake_hex: list = field(default_factory=list)
    fake_sni: list = field(default_factory=list)
    fake_gen: int = 0
    fake_resend: int = 1

    # Moddan bağımsız ayarlar
    extra_ports: list = field(default_factory=list)
    dns_addr: str = ""
    dns_port: int = 53
    dnsv6_addr: str = ""
    dnsv6_port: int = 53
    dns_verbose: bool = False
    blacklist: bool = False
    allow_no_sni: bool = False
    hosts: list = field(default_factory=list)

    @property
    def splits_packets(self):
        """Paketi bölmek mi (native), yoksa TCP penceresini küçültmek mi?

        Pencere yönteminde site adı ilk pakette görünmediğinden liste
        kullanılıyorsa her zaman bölme yöntemi seçilir.
        """
        return (self.native_frag or self.reverse_frag or self.frag_by_sni
                or self.split_name or self.blacklist)

    @property
    def shrinks_window(self):
        return bool(self.http_frag or self.https_frag) and not self.splits_packets

    @property
    def sends_fakes(self):
        return bool(self.set_ttl or self.auto_ttl or self.wrong_checksum or self.wrong_seq)

    def matches(self, host):
        """Alan adı (veya üst alanı) listede mi? Liste kapalıysa her site uygundur."""
        if not self.blacklist:
            return True
        if not host:
            return self.allow_no_sni
        labels = host.lower().rstrip(".").split(".")
        return any(".".join(labels[i:]) in self.hosts for i in range(len(labels)))


# Mod değişince korunan ayarlar
INDEPENDENT = ("extra_ports", "dns_addr", "dns_port", "dnsv6_addr", "dnsv6_port",
               "dns_verbose", "blacklist", "allow_no_sni", "hosts")

_LEGACY = dict(block_passive=True, host_replace=True, host_remove_space=True)
_MODERN = dict(http_frag=2, https_frag=2, native_frag=True, reverse_frag=True, max_payload=1200)
_AUTO = dict(auto_ttl=True, min_ttl=3)

PRESETS = {
    "turkiye": ("Türkiye (önerilen)", dict(_MODERN, set_ttl=5, block_quic=True)),
    "guclu": ("Güçlü: site adını ortasından böl",
              dict(_MODERN, split_name=True, set_ttl=5, wrong_seq=True, block_quic=True)),
    "mod9": ("Mod 9: yanlış sıra + sağlama, QUIC kapalı",
             dict(_MODERN, wrong_seq=True, wrong_checksum=True, block_quic=True)),
    "mod8": ("Mod 8: yanlış sıra + sağlama", dict(_MODERN, wrong_seq=True, wrong_checksum=True)),
    "mod7": ("Mod 7: yanlış sağlama", dict(_MODERN, wrong_checksum=True)),
    "mod6": ("Mod 6: yanlış sıra numarası", dict(_MODERN, wrong_seq=True)),
    "mod5": ("Mod 5: otomatik TTL", dict(_MODERN, **_AUTO)),
    "mod4": ("Mod 4: en hızlı, parçalama yok", dict(_LEGACY)),
    "mod3": ("Mod 3: hızlı", dict(_LEGACY, https_frag=40)),
    "mod2": ("Mod 2: dengeli", dict(_LEGACY, http_frag=2, http_persistent_frag=2,
                                    http_persistent_nowait=True, https_frag=40)),
    "mod1": ("Mod 1: en uyumlu, yavaş", dict(_LEGACY, http_frag=2, http_persistent_frag=2,
                                             http_persistent_nowait=True, https_frag=2)),
}

DNS_CHOICES = {
    "yandex": ("Yandex DNS", dict(dns_addr="77.88.8.8", dns_port=1253,
                                  dnsv6_addr="2a02:6b8::feed:ff", dnsv6_port=1253)),
    "quad9": ("Quad9 DNS", dict(dns_addr="9.9.9.9", dns_port=9953,
                                dnsv6_addr="2620:fe::fe", dnsv6_port=9953)),
    "kapali": ("Yönlendirme yok", dict(dns_addr="", dns_port=53, dnsv6_addr="", dnsv6_port=53)),
}


def with_preset(settings, name):
    kept = {key: getattr(settings, key) for key in INDEPENDENT}
    return Settings(preset=name, **PRESETS[name][1], **kept)


def default_settings():
    return replace(with_preset(Settings(), "turkiye"), **DNS_CHOICES["yandex"][1])


# --- Doğrulama ve dosya ----------------------------------------------------

RANGES = {
    "http_frag": (0, 65535), "http_persistent_frag": (0, 65535), "https_frag": (0, 65535),
    "max_payload": (0, 65535), "set_ttl": (0, 255), "auto_ttl_a1": (0, 255),
    "auto_ttl_a2": (0, 255), "auto_ttl_max": (0, 255), "min_ttl": (0, 255),
    "fake_gen": (0, 30), "fake_resend": (1, 30), "dns_port": (1, 65535), "dnsv6_port": (1, 65535),
}


def host_name(text):
    try:
        name = str(text).strip().strip(".").encode("idna").decode("ascii").lower()
    except UnicodeError:
        name = ""
    if not name or len(name) > 253 or not all(c.isalnum() or c in "-._" for c in name):
        raise ValueError(f"geçersiz alan adı: {text}")
    return name


def _number_list(values, low, high, label):
    numbers = sorted({int(value) for value in values})
    if any(not low <= number <= high for number in numbers):
        raise ValueError(f"{label} {low}-{high} arasında olmalı")
    return numbers


def validate(settings):
    """Türleri ve aralıkları denetler; temizlenmiş yeni bir Settings döndürür."""
    default = Settings()
    for item in fields(Settings):
        value, expected = getattr(settings, item.name), type(getattr(default, item.name))
        if type(value) is not expected:
            raise ValueError(f"{item.name}: {expected.__name__} bekleniyordu")
    for name, (low, high) in RANGES.items():
        if not low <= getattr(settings, name) <= high:
            raise ValueError(f"{name} {low}-{high} arasında olmalı")
    if settings.preset != "ozel" and settings.preset not in PRESETS:
        raise ValueError(f"bilinmeyen mod: {settings.preset}")

    fake_hex = [str(text).strip().lower() for text in settings.fake_hex]
    for text in fake_hex:
        if not 1 <= len(bytes.fromhex(text)) <= MAX_FAKE_SIZE:
            raise ValueError(f"sahte paket 1-{MAX_FAKE_SIZE} bayt olmalı")
    return replace(
        settings,
        dns_addr=str(ipaddress.IPv4Address(settings.dns_addr)) if settings.dns_addr else "",
        dnsv6_addr=str(ipaddress.IPv6Address(settings.dnsv6_addr)) if settings.dnsv6_addr else "",
        extra_ports=_number_list(settings.extra_ports, 1, 65535, "port"),
        ip_ids=_number_list(settings.ip_ids, 0, 65535, "IP ID"),
        hosts=sorted({host_name(host) for host in settings.hosts}),
        fake_sni=[host_name(host) for host in settings.fake_sni],
        fake_hex=fake_hex,
    )


def from_json(text):
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("ayarlar bir JSON nesnesi olmalı")
    unknown = set(data) - {item.name for item in fields(Settings)}
    if unknown:
        raise ValueError(f"bilinmeyen ayar: {', '.join(sorted(unknown))}")
    return validate(Settings(**data))


def to_json(settings):
    return json.dumps(asdict(settings), ensure_ascii=False, indent=2) + "\n"


def load(path=CONFIG_PATH):
    try:
        return from_json(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default_settings()


def save(settings, path=CONFIG_PATH):
    path = Path(path)
    text = to_json(validate(settings))
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.chmod(0o644)
    os.replace(temporary, path)


def parse_host_lines(text):
    lines = (line.split("#")[0].strip() for line in text.splitlines())
    return [line for line in lines if line]


# --- GoodbyeDPI seçenekleri ------------------------------------------------

def add_goodbyedpi_options(parser):
    """GoodbyeDPI'nin seçeneklerini aynı adlarla ekler."""
    switch = lambda *names, dest, text: parser.add_argument(*names, dest=dest, action="store_true", help=text)
    number = lambda *names, dest, text, **extra: parser.add_argument(
        *names, dest=dest, type=int, metavar="N", help=text, **extra)

    for digit in "123456789":
        parser.add_argument(f"-{digit}", dest="mode", action="store_const", const=f"mod{digit}",
                            help=PRESETS[f"mod{digit}"][0])
    switch("-p", dest="block_passive", text="pasif DPI yanıtlarını engelle")
    switch("-q", dest="block_quic", text="QUIC/HTTP3'ü engelle")
    switch("-r", dest="host_replace", text="Host yerine hoSt yaz")
    switch("-s", dest="host_remove_space", text="Host başlığındaki boşluğu kaldır")
    switch("-m", dest="host_mix_case", text="alan adını karışık harfle yaz (tEsT.cOm)")
    number("-f", dest="http_frag", text="HTTP parçalama boyutu")
    number("-k", dest="http_persistent_frag", text="sonraki HTTP isteklerinde parçalama boyutu")
    switch("-n", dest="http_persistent_nowait", text="-k ile ilk parçanın onayını bekleme")
    number("-e", dest="https_frag", text="HTTPS parçalama boyutu")
    switch("-a", dest="additional_space", text="metot ile adres arasına ek boşluk (-s'yi açar)")
    switch("-w", dest="http_all_ports", text="HTTP'yi tüm portlarda ara")
    number("--port", dest="extra_ports", text="ek TCP portu", action="append")
    number("--ip-id", dest="ip_ids", text="engellenecek ek IP ID", action="append")
    parser.add_argument("--dns-addr", help="IPv4 DNS sunucusu")
    number("--dns-port", dest="dns_port", text="IPv4 DNS portu")
    parser.add_argument("--dnsv6-addr", help="IPv6 DNS sunucusu")
    number("--dnsv6-port", dest="dnsv6_port", text="IPv6 DNS portu")
    switch("--dns-verb", dest="dns_verbose", text="DNS yönlendirmelerini günlüğe yaz")
    parser.add_argument("--blacklist", dest="blacklist_file", action="append", metavar="DOSYA",
                        help="yalnızca dosyadaki sitelere uygula")
    switch("--allow-no-sni", dest="allow_no_sni", text="liste açıkken adı okunamayanlara da uygula")
    switch("--frag-by-sni", dest="frag_by_sni", text="site adının hemen önünden böl")
    switch("--split-name", dest="split_name", text="site adını ortasından böl (PardusDPI'ye özgü)")
    number("--set-ttl", dest="set_ttl", text="sahte paket TTL değeri")
    parser.add_argument("--auto-ttl", nargs="?", const="1-4-10", metavar="a1-a2-m",
                        help="sahte paket TTL değerini otomatik bul")
    number("--min-ttl", dest="min_ttl", text="sahte paket için en az uzaklık")
    switch("--wrong-chksum", dest="wrong_checksum", text="sahte pakette yanlış sağlama")
    switch("--wrong-seq", dest="wrong_seq", text="sahte pakette yanlış sıra numarası")
    switch("--native-frag", dest="native_frag", text="paketi bölerek gönder")
    switch("--reverse-frag", dest="reverse_frag", text="parçaları ters sırada gönder")
    parser.add_argument("--fake-from-hex", dest="fake_hex", action="append", metavar="HEX",
                        help="sahte paket içeriği")
    parser.add_argument("--fake-with-sni", dest="fake_sni", action="append", metavar="ALAN",
                        help="bu adla sahte paket üret")
    number("--fake-gen", dest="fake_gen", text="rastgele sahte paket sayısı")
    number("--fake-resend", dest="fake_resend", text="her sahte paketi kaç kez gönder")
    number("--max-payload", dest="max_payload", text="bundan büyük paketleri işleme",
           nargs="?", const=1200)


def from_goodbyedpi_options(args):
    """Ayrıştırılmış GoodbyeDPI seçeneklerinden Settings üretir."""
    settings = with_preset(Settings(), args.mode) if args.mode else Settings()
    changes = {}
    for item in fields(Settings):
        value = getattr(args, item.name, None)
        if item.name != "auto_ttl" and value not in (None, False):
            changes[item.name] = value
    if args.auto_ttl:
        try:
            a1, a2, limit = (int(part) for part in args.auto_ttl.split("-"))
        except ValueError:
            raise ValueError("--auto-ttl biçimi a1-a2-m olmalı, örnek: 1-4-10") from None
        changes.update(auto_ttl=True, auto_ttl_a1=a1, auto_ttl_a2=a2, auto_ttl_max=limit)
        changes.setdefault("min_ttl", 3)
    elif args.set_ttl:
        changes["auto_ttl"] = False  # GoodbyeDPI'de de sabit TTL otomatiği kapatır
    if args.blacklist_file:
        changes["blacklist"] = True
        changes["hosts"] = [host for name in args.blacklist_file
                            for host in parse_host_lines(Path(name).read_text(encoding="utf-8"))]
    if set(changes) - set(INDEPENDENT):
        changes["preset"] = "ozel"
    return validate(replace(settings, **changes))


def parse_goodbyedpi(argv):
    parser = argparse.ArgumentParser()
    add_goodbyedpi_options(parser)
    return from_goodbyedpi_options(parser.parse_args(argv))
