"""nftables kuralları: yalnızca gerekli paketleri motora yönlendirir."""
import shutil
import subprocess

from .nfqueue import MARK, QUEUE

PRIVATE_V4 = "0.0.0.0/8, 10.0.0.0/8, 100.64.0.0/10, 127.0.0.0/8, 169.254.0.0/16, 172.16.0.0/12, 192.168.0.0/16"
PRIVATE_V6 = "::1, fc00::/7, fe80::/10"
FIRST_PACKETS = 12  # bağlantının yalnızca başı incelenir

# Tabloyu önce tanımlamak, silmeyi tablo yokken de hatasız yapar.
REMOVE = "table inet pardusdpi\ndelete table inet pardusdpi\n"


def _chain(name, kind, hook, priority, rules):
    if not rules:
        return ""
    body = "".join(f"    {rule}\n" for rule in rules)
    return (f"  chain {name} {{\n    type {kind} hook {hook} priority {priority}; policy accept;\n"
            f"{body}  }}\n")


def _dns_rules(settings):
    nat, guard = [], []
    for family, address, port, local in (
            ("ip", settings.dns_addr, settings.dns_port, "127.0.0.0/8"),
            ("ip6", settings.dnsv6_addr, settings.dnsv6_port, "::1")):
        match = f"{family} daddr != {local} meta l4proto {{ tcp, udp }} th dport 53"
        if address:
            if settings.dns_verbose:
                nat.append(f'{match} log prefix "pardusdpi dns: "')
            target = f"[{address}]" if family == "ip6" else address
            nat.append(f"{match} counter name dns dnat {family} to {target}:{port}")
        elif settings.dns_addr or settings.dnsv6_addr:
            # Diğer IP sürümünden giden sorgular yönlendirmeyi atlamasın.
            guard.append(f"{match} reject")
    return nat, guard


def build(settings):
    ports = ", ".join(str(port) for port in sorted({80, 443, *settings.extra_ports}))
    skip = lambda way: [f"ip {way} {{ {PRIVATE_V4} }} return", f"ip6 {way} {{ {PRIVATE_V6} }} return"]
    queue = f"queue num {QUEUE} bypass"
    nat, guard = _dns_rules(settings)
    if settings.block_quic:
        guard += [*skip("daddr"), "udp dport 443 counter name quic reject"]

    data = "tcp flags & (syn | rst) == 0"
    outgoing = [f"meta mark & {MARK:#x} != 0 return", 'oifname "lo" return', *skip("daddr")]
    if settings.http_persistent_frag:
        outgoing.append(f"tcp dport 80 {data} {queue}")
    scope = "meta l4proto tcp" if settings.http_all_ports else f"tcp dport {{ {ports} }}"
    outgoing.append(f"{scope} {data} ct original packets < {FIRST_PACKETS} {queue}")

    # Sunucunun ilk paketleri: TTL, pencere, sahte engel yanıtları ve bağlantı durumu
    incoming = ['iifname "lo" return', *skip("saddr"),
                f"tcp sport {{ {ports} }} tcp flags & rst == rst {queue}",
                f"tcp sport {{ {ports} }} ct reply packets < {FIRST_PACKETS} {queue}"]

    return (REMOVE + "table inet pardusdpi {\n  counter dns { }\n  counter quic { }\n"
            + _chain("untracked", "filter", "output", -300, [f"meta mark & {MARK:#x} != 0 notrack"])
            + _chain("dns", "nat", "output", -100, nat)
            + _chain("guard", "filter", "output", -10, guard)
            + _chain("outgoing", "filter", "output", 0, outgoing)
            + _chain("incoming", "filter", "input", -10, incoming) + "}\n")


def apply(text):
    subprocess.run(["nft", "-f", "-"], input=text, text=True, check=True)


def flush_dns_cache():
    """Önbellekte kalan engelli DNS yanıtlarını temizler."""
    if shutil.which("resolvectl"):
        subprocess.run(["resolvectl", "flush-caches"], check=False, capture_output=True)
