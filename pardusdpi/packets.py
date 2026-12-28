"""IPv4/IPv6 TCP paketleri ile TLS ve HTTP içeriklerinin çözümlenmesi."""
import re
import socket
import ssl
import struct
import sys
from array import array

FIN, SYN, RST, PSH, ACK = 0x01, 0x02, 0x04, 0x08, 0x10


def checksum(data):
    if len(data) % 2:
        data += b"\0"
    total = sum(array("H", data))
    while total >> 16:
        total = (total & 0xFFFF) + (total >> 16)
    total = ~total & 0xFFFF
    return total if sys.byteorder == "big" else ((total & 0xFF) << 8) | (total >> 8)


class Packet:
    """Parçalanmamış tek bir TCP paketi. parse() uygun olmayan paket için None döndürür."""

    def __init__(self, version, ip, tcp, payload):
        self.version, self.ip, self.tcp, self.payload = version, ip, tcp, payload
        self.sport, self.dport, self.seq, self.ack = struct.unpack_from("!HHII", tcp)
        self.flags = tcp[13]
        if version == 4:
            self.src, self.dst, self.ttl = ip[12:16], ip[16:20], ip[8]
            self.ip_id = int.from_bytes(ip[4:6], "big")
        else:
            self.src, self.dst, self.ttl = ip[8:24], ip[24:40], ip[7]
            self.ip_id = None

    @classmethod
    def parse(cls, raw):
        if len(raw) < 20:
            return None
        version = raw[0] >> 4
        if version == 4:
            size, end = (raw[0] & 15) * 4, int.from_bytes(raw[2:4], "big")
            if size < 20 or raw[9] != 6 or int.from_bytes(raw[6:8], "big") & 0x3FFF:
                return None
        elif version == 6 and len(raw) >= 40:
            size, end = 40, 40 + int.from_bytes(raw[4:6], "big")
            if raw[6] != 6:
                return None
        else:
            return None
        if end > len(raw) or end < size + 20:
            return None
        start = size + (raw[size + 12] >> 4) * 4
        if not size + 20 <= start <= end:
            return None
        return cls(version, raw[:size], raw[size:start], raw[start:end])

    @property
    def destination(self):
        family = socket.AF_INET if self.version == 4 else socket.AF_INET6
        return socket.inet_ntop(family, self.dst)

    def build(self, payload=None, offset=0, *, last=True, ttl=None, window=None,
              seq_shift=0, ack_shift=0, id_shift=0, bad_checksum=False):
        """Aynı bağlantıya ait, verilen değişiklikleri taşıyan ham paketi üretir."""
        payload = self.payload if payload is None else payload
        ip, tcp = bytearray(self.ip), bytearray(self.tcp)
        struct.pack_into("!II", tcp, 4, (self.seq + offset + seq_shift) & 0xFFFFFFFF,
                         (self.ack + ack_shift) & 0xFFFFFFFF)
        if not last:
            tcp[13] &= ~(FIN | PSH)
        if window is not None:
            struct.pack_into("!H", tcp, 14, window)
        tcp[16:18] = b"\0\0"

        size = len(tcp) + len(payload)
        if self.version == 4:
            struct.pack_into("!H", ip, 2, len(ip) + size)
            struct.pack_into("!H", ip, 4, (self.ip_id + id_shift) & 0xFFFF)
            if ttl:
                ip[8] = ttl
            ip[10:12] = b"\0\0"
            struct.pack_into("!H", ip, 10, checksum(bytes(ip)))
            pseudo = self.src + self.dst + struct.pack("!HH", 6, size)
        else:
            struct.pack_into("!H", ip, 4, size)
            if ttl:
                ip[7] = ttl
            pseudo = self.src + self.dst + struct.pack("!II", size, 6)
        value = checksum(pseudo + bytes(tcp) + payload)
        struct.pack_into("!H", tcp, 16, value ^ 0x5A5A if bad_checksum else value)
        return bytes(ip) + bytes(tcp) + payload


# --- TLS -------------------------------------------------------------------

def is_client_hello(data):
    return len(data) >= 6 and data[0] == 0x16 and data[1] == 3 and data[5] == 1


def hello_complete(data):
    return len(data) >= 5 + int.from_bytes(data[3:5], "big")


def find_sni(data):
    """ClientHello içindeki alan adının (başlangıç, bitiş) konumu; yoksa None."""
    if not is_client_hello(data):
        return None
    try:
        pos = 5 + 4 + 2 + 32                                  # başlıklar, sürüm, random
        pos += 1 + data[pos]                                  # session id
        pos += 2 + int.from_bytes(data[pos:pos + 2], "big")   # cipher suites
        pos += 1 + data[pos]                                  # compression
        end = pos + 2 + int.from_bytes(data[pos:pos + 2], "big")
        pos += 2
        while pos + 4 <= end:
            kind, length = struct.unpack_from("!HH", data, pos)
            pos += 4
            if kind == 0:  # server_name: liste boyu(2) tür(1) ad boyu(2) ad
                size = int.from_bytes(data[pos + 3:pos + 5], "big")
                start = pos + 5
                return (start, start + size) if size and start + size <= len(data) else None
            pos += length
    except (IndexError, struct.error):
        pass
    return None


def make_client_hello(host):
    """Verilen adla gerçek görünümlü, tek pakete sığan bir ClientHello üretir."""
    context = ssl.create_default_context()
    context.set_ecdh_curve("prime256v1")  # büyük anahtar paylarını önler
    context.set_alpn_protocols(["h2", "http/1.1"])
    outgoing = ssl.MemoryBIO()
    tls = context.wrap_bio(ssl.MemoryBIO(), outgoing, server_hostname=host)
    try:
        tls.do_handshake()
    except ssl.SSLWantReadError:
        pass
    return outgoing.read()


# --- HTTP ------------------------------------------------------------------

METHODS = {b"GET", b"HEAD", b"POST", b"PUT", b"DELETE", b"CONNECT", b"OPTIONS", b"PATCH"}
# Pencere yönteminde istek "T / HTTP/1.1" gibi metodun ortasından başlayabilir.
REQUEST = re.compile(rb"([A-Z]*) (\S+) HTTP/1\.[01]\r\n")
HOST = re.compile(rb"\r\n(host):( ?)([^\r\n]+)", re.IGNORECASE)
USER_AGENT = re.compile(rb"\r\nuser-agent:[^\r\n]*", re.IGNORECASE)


class HttpRequest:
    def __init__(self, data, line, host):
        self.data, self.line, self.host_match = data, line, host
        self.has_method = line.group(1) in METHODS
        name = host.group(3).decode("latin-1").strip()
        self.host = name if name.endswith("]") else name.rsplit(":", 1)[0]

    @classmethod
    def parse(cls, data):
        line = REQUEST.match(data)
        host = HOST.search(data, line.end() - 2) if line else None
        return cls(data, line, host) if host else None

    @staticmethod
    def name_middle(data):
        """Host başlığındaki alan adının orta konumu."""
        return sum(HOST.search(data).span(3)) // 2

    def disguised(self, settings):
        """Başlık değişikliklerini uygular. TCP sıra numaraları için boy hiç değişmez."""
        data, host = bytearray(self.data), self.host_match
        if settings.host_replace:
            data[host.start(1):host.end(1)] = b"hoSt"
        if settings.host_mix_case:
            name = host.group(3).lower()
            data[host.start(3):host.end(3)] = bytes(
                c - 32 if i % 2 and 97 <= c <= 122 else c for i, c in enumerate(name))
        if host.group(2) and (settings.host_remove_space or settings.additional_space):
            # Silinen boşluk, boyu korumak için zararsız bir yere eklenir.
            agent = USER_AGENT.search(self.data)
            if settings.additional_space:
                target = self.line.start(2)
            else:
                target = agent.end() if agent else None
            if target is not None:
                source = host.start(2)
                del data[source]
                data.insert(target - (target > source), 0x20)
        return bytes(data)


REDIRECTS = (b"HTTP/1.1 302 ", b"HTTP/1.0 302 ")


def is_block_redirect(data):
    """Pasif DPI'nin araya soktuğu 'engellendi' yönlendirmesi mi?"""
    return (data.startswith(REDIRECTS) and b"\r\nLocation: http://" in data
            and b"\r\nConnection: close" in data)
