"""Hangi paketin nasıl değiştirileceğine karar veren motor. Ağa doğrudan erişmez."""
import os

from .packets import (ACK, RST, SYN, HttpRequest, find_sni, hello_complete, is_block_redirect,
                      is_client_hello, make_client_hello)
from .settings import MAX_FAKE_SIZE
from .stats import RecentItems, Stats

DECOY_HOST = "www.w3.org"
DECOY_HTTP = (b"GET / HTTP/1.1\r\nHost: www.w3.org\r\nUser-Agent: Mozilla/5.0\r\n"
              b"Accept: */*\r\nAccept-Encoding: gzip, deflate\r\n\r\n")
DROP = object()
PASSIVE_IP_IDS = range(16)
MAX_HELLO_SEGMENTS = 8
TLS_ALERT = 0x15


def hop_count(ttl):
    """Gelen TTL'den sunucuya olan yönlendirici sayısı; kestirilemezse None."""
    for initial in (64, 128, 255):
        if ttl <= initial:
            return initial - ttl if initial - ttl <= 40 else None
    return None


def cut(data, *positions):
    """Veriyi konumlardan böler: [(konum, parça), ...]"""
    points = [0, *sorted({p for p in positions if 0 < p < len(data)}), len(data)]
    return [(a, data[a:b]) for a, b in zip(points, points[1:])]


class Engine:
    def __init__(self, settings, stats=None):
        self.settings = settings
        self.stats = stats or Stats()
        self.https_ports = {443, *settings.extra_ports}
        self.http_ports = {80, *settings.extra_ports}
        self.passive_ids = {*PASSIVE_IP_IDS, *settings.ip_ids}
        self.ttls = RecentItems()     # sunucudan gelen SYN-ACK TTL değerleri
        self.held = RecentItems()     # devamı beklenen ClientHello parçaları
        self.requests = RecentItems() # daha önce HTTP isteği görülen bağlantılar
        self.observed = RecentItems()
        custom = [bytes.fromhex(text) for text in settings.fake_hex]
        custom += [make_client_hello(host)[:MAX_FAKE_SIZE] for host in settings.fake_sni]
        custom += [os.urandom(200) for _ in range(settings.fake_gen)]
        self.https_decoys = custom or [make_client_hello(DECOY_HOST)[:MAX_FAKE_SIZE]]
        self.http_decoys = custom or [DECOY_HTTP]

    # --- Gelen paketler ---

    def inbound(self, packet):
        """None: olduğu gibi geçir, DROP: at, bytes: bununla değiştir."""
        settings, flow = self.settings, (packet.src, packet.sport, packet.dport)
        suspicious = settings.block_passive and packet.ip_id in self.passive_ids
        if packet.flags & (SYN | ACK) == SYN | ACK:
            for table in (self.held, self.requests, self.observed):
                table.pop(flow, None)  # aynı port yeni bir bağlantıda kullanılıyor
            self.stats.forget(flow)
            self.ttls[flow] = packet.ttl
            if settings.shrinks_window:
                size = settings.http_frag if packet.sport == 80 else settings.https_frag
                if size:
                    return packet.build(window=size)
        elif packet.flags & RST:
            # İstekten önce gelen RST gerçek bir ret yanıtıdır, ona dokunulmaz.
            if suspicious and self.stats.knows(flow):
                self.stats.passive_drop()
                return DROP
            self.stats.reply(flow, False)
        elif packet.payload:
            if suspicious and is_block_redirect(packet.payload):
                self.stats.passive_drop()
                return DROP
            self.stats.reply(flow, packet.payload[0] != TLS_ALERT)
        return None

    # --- Giden paketler ---

    def outbound(self, packet, uid=None):
        """None: olduğu gibi geçir; liste: özgün paket yerine bunları gönder."""
        if not packet.payload or packet.flags & SYN:
            return None
        if self.settings.shrinks_window:
            self._observe(packet, uid)
        if packet.dport in self.https_ports:
            result = self._https(packet, uid)
            if result is not None:
                return result
        if packet.dport in self.http_ports or self.settings.http_all_ports:
            return self._http(packet, uid)
        return None

    def _observe(self, packet, uid):
        """Pencere yönteminde istek parça parça gelir; adı yalnızca izleme için birleştirir."""
        flow = (packet.dst, packet.dport, packet.sport)
        start, data, count = self.observed.get(flow, (packet.seq, b"", 0))
        if data is None or packet.seq != (start + len(data)) & 0xFFFFFFFF:
            return
        data, count = data + packet.payload, count + 1
        sni, request = find_sni(data), HttpRequest.parse(data)
        if sni or request:
            host = data[slice(*sni)].decode("ascii", "replace") if sni else request.host
            self.stats.request(flow, uid, host, "HTTPS" if sni else "HTTP", count, 0)
            data = None
        self.observed[flow] = (start, data, count)

    def _note(self, packet, uid, host, protocol, pieces=0, fakes=0, touched=True):
        if not self.settings.shrinks_window:
            flow = (packet.dst, packet.dport, packet.sport)
            self.stats.request(flow, uid, host, protocol, pieces, fakes, touched)

    def _https(self, packet, uid):
        settings, data, sizes = self.settings, packet.payload, [len(packet.payload)]
        flow = (packet.dst, packet.dport, packet.sport)
        # Güncel tarayıcıların ClientHello'su iki pakete yayılır. Site adını bulmak ve
        # doğru bölmek için devamı beklenir; gelmezse çekirdek ilk parçayı yeniden iletir.
        held = self.held.pop(flow, None)
        if held and packet.seq == (held[0].seq + len(held[1])) & 0xFFFFFFFF:
            packet, data, sizes = held[0], held[1] + data, held[2] + sizes
            retry = False
        else:
            retry = held is not None
        if not is_client_hello(data):
            return None
        wants_whole = settings.splits_packets and not retry and len(sizes) < MAX_HELLO_SEGMENTS
        if wants_whole and not hello_complete(data):
            self.held[flow] = (packet, data, sizes)
            return []

        sni = find_sni(data)
        host = data[slice(*sni)].decode("ascii", "replace") if sni else ""
        if not settings.matches(host):
            self._note(packet, uid, host, "HTTPS", touched=False)
            return None if len(sizes) == 1 else self._segments(packet, data, 0, max(sizes))
        size = settings.https_frag
        if sni and settings.split_name:
            size = sum(sni) // 2
        elif sni and settings.frag_by_sni:
            size = sni[0]
        if not settings.splits_packets:
            size = 0
        fakes = self._decoys(packet, self.https_decoys)
        pieces = self._segments(packet, data, size, max(sizes))
        self._note(packet, uid, host, "HTTPS", len(pieces), len(fakes))
        return fakes + pieces

    def _http(self, packet, uid):
        settings = self.settings
        flow = (packet.dst, packet.dport, packet.sport)
        # Site adı ilk pakettedir; boyut sınırı yalnızca sonraki paketleri atlar.
        if (settings.max_payload and len(packet.payload) > settings.max_payload
                and flow in self.requests and self.requests[flow] != packet.seq):
            return None
        request = HttpRequest.parse(packet.payload)
        if not request:
            return None
        if not settings.matches(request.host):
            self._note(packet, uid, request.host, "HTTP", touched=False)
            return None
        previous = self.requests.get(flow)
        first = previous is None or previous == packet.seq
        if first:
            self.requests[flow] = packet.seq
        data = request.disguised(settings)
        limit = len(data)
        fakes = self._decoys(packet, self.http_decoys)
        if first or not settings.http_persistent_frag:
            size = settings.http_frag if settings.splits_packets else 0
            if settings.split_name:
                size = request.name_middle(data)
            pieces = self._segments(packet, data, size, limit)
            self._note(packet, uid, request.host, "HTTP", len(pieces), len(fakes))
            return fakes + pieces
        # Bağlantıdaki sonraki istekler (-k)
        size = settings.http_persistent_frag if request.has_method else 0
        pieces = self._segments(packet, data, size, limit, reverse=False)
        if size and not settings.http_persistent_nowait:
            # Kalanı, sunucu ilk parçayı onaylayınca çekirdek kendisi yeniden iletir.
            pieces = pieces[:1]
        self._note(packet, uid, request.host, "HTTP", len(pieces), len(fakes))
        return fakes + pieces

    def _segments(self, packet, data, size, limit, reverse=None):
        """Veriyi size konumundan ikiye böler; hiçbir paket limit'i aşmaz."""
        reverse = self.settings.reverse_frag if reverse is None else reverse
        halves = cut(data, size)
        groups = [[(start + a, piece) for a, piece in cut(half, *range(limit, len(half), limit))]
                  for start, half in halves]
        if reverse:
            groups.reverse()
        pieces = [piece for group in groups for piece in group]
        return [packet.build(piece, start, last=start + len(piece) == len(data), id_shift=index)
                for index, (start, piece) in enumerate(pieces)]

    def _fake_ttl(self, packet):
        """Sahte paketin TTL'i; gönderilmemesi gerekiyorsa 0."""
        settings = self.settings
        received = self.ttls.get((packet.dst, packet.dport, packet.sport))
        hops = hop_count(received) if received else None
        if hops is None:
            return settings.set_ttl  # otomatik yöntem uzaklık bilinmeden çalışamaz
        if settings.min_ttl and hops < settings.min_ttl:
            return 0
        if settings.set_ttl:
            # GoodbyeDPI'den farklı: yakın sunucularda sahte paketin hedefe varmasını önler.
            return min(settings.set_ttl, hops)
        a1, a2, limit = settings.auto_ttl_a1, settings.auto_ttl_a2, settings.auto_ttl_max
        if hops <= a1:
            return 0
        ttl = hops - a2
        if ttl < a2 and hops <= 9:
            ttl = hops - a1 - int((a2 - a1) * hops / 10)
        return max(min(ttl, limit) if limit else ttl, 0)

    def _decoys(self, packet, payloads):
        settings, variants = self.settings, []
        if settings.set_ttl or settings.auto_ttl:
            ttl = self._fake_ttl(packet)
            if ttl:
                variants.append(dict(ttl=ttl))
        if settings.wrong_checksum:
            variants.append(dict(bad_checksum=True))
        if settings.wrong_seq:
            variants.append(dict(seq_shift=-10000, ack_shift=-66000))
        return [packet.build(payload, **variant)
                for payload in payloads for variant in variants
                for _ in range(settings.fake_resend)]
