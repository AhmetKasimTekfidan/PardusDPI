"""Yalıtılmış ağda DPI, sunucu ve DNS benzetimi. Yalnızca test makinesinde çalıştırın.

dpi:    yönlendiricide yasak adı görünce bağlantıyı RST ile keser ve paketi atar.
server: HTTP(S) ve DNS sunucusu.
"""
import http.server
import socket
import ssl
import struct
import sys
import threading
from pathlib import Path

sys.path.insert(0, "/usr/lib/pardusdpi")
from pardusdpi import nfqueue  # noqa: E402
from pardusdpi.packets import ACK, RST, SYN, HttpRequest, Packet, find_sni, is_client_hello  # noqa: E402

FORBIDDEN = b"engelli.test"
MODE_FILE = Path("/tmp/dpi_mode")


class V6Server(http.server.ThreadingHTTPServer):
    address_family = socket.AF_INET6


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):
        size = 3_000_000 if self.path == "/buyuk" else 3
        self.send_response(200)
        self.send_header("Content-Length", str(size))
        self.end_headers()
        self.wfile.write(b"ok\n" if size == 3 else b"x" * size)

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        self.send_response(200)
        text = f"{len(body)}\n".encode()
        self.send_header("Content-Length", str(len(text)))
        self.end_headers()
        self.wfile.write(text)

    def log_message(self, *_):
        pass


def dns(address, port, answer4, answer6):
    family = socket.AF_INET6 if ":" in address else socket.AF_INET
    sock = socket.socket(family, socket.SOCK_DGRAM)
    sock.bind((address, port))
    while True:
        query, peer = sock.recvfrom(1500)
        end = query.index(b"\0", 12) + 5
        kind = struct.unpack_from("!H", query, end - 4)[0]
        data = {1: socket.inet_aton(answer4),
                28: socket.inet_pton(socket.AF_INET6, answer6)}.get(kind)
        reply = query[:2] + b"\x81\x80\0\1" + (b"\0\1" if data else b"\0\0") + b"\0\0\0\0" + query[12:end]
        if data:
            reply += b"\xc0\x0c" + struct.pack("!HHIH", kind, 1, 1, len(data)) + data
        sock.sendto(reply, peer)


def server(folder):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(f"{folder}/cert.pem", f"{folder}/key.pem")
    for port in (80, 443, 8443):
        for kind, address in ((http.server.ThreadingHTTPServer, "203.0.113.1"), (V6Server, "2001:db8:2::1")):
            web = kind((address, port), Handler)
            if port != 80:
                web.socket = context.wrap_socket(web.socket, server_side=True, do_handshake_on_connect=False)
            threading.Thread(target=web.serve_forever).start()
    for address in ("77.88.8.8", "2a02:6b8::feed:ff"):
        threading.Thread(target=dns, args=(address, 1253, "203.0.113.1", "2001:db8:2::1")).start()
        # 53 numaralı port: ağın bozduğu yanıt
        threading.Thread(target=dns, args=(address, 53, "203.0.113.66", "2001:db8:2::66")).start()


def dpi():
    """paket:  her paketi tek başına, TLS/HTTP olarak çözümler.
    pasif:  paket gibi, ama paketi atmaz; yalnızca sahte RST gönderir.
    arama:  her pakette yasak adı düz metin olarak arar.
    akis:   bağlantının ilk verisini inceler; ad yasaksa keser, izinliyse bağlantıyı
            bir daha incelemez. Bölünmüş veriyi sıraya koyup birleştirir."""
    queue, sender, flows = nfqueue.Queue(100), nfqueue.RawSender(), {}
    for identity, _, raw, _ in queue.packets():
        packet, blocked = Packet.parse(raw), False
        if packet and packet.dport in (80, 443, 8443):
            flow = (packet.src, packet.sport, packet.dport)
            if packet.flags & SYN:
                flows[flow] = {"start": packet.seq + 1, "parts": {}, "allowed": False}
            elif packet.payload and MODE_FILE.read_text().strip() == "arama":
                blocked = FORBIDDEN in packet.payload
            elif packet.payload and MODE_FILE.read_text().strip() in ("paket", "pasif"):
                sni, request = find_sni(packet.payload), HttpRequest.parse(packet.payload)
                blocked = (bool(sni) and packet.payload[slice(*sni)] == FORBIDDEN
                           or bool(request) and request.has_method and request.host == FORBIDDEN.decode())
            elif packet.payload and flow in flows and not flows[flow]["allowed"]:
                state, data = flows[flow], packet.payload
                whole = is_client_hello(data) or b"\r\nHost:" in data
                if whole and FORBIDDEN not in data:
                    state["allowed"] = True
                else:
                    state["parts"][packet.seq - state["start"]] = data
                    stream = b"".join(state["parts"][k] for k in sorted(state["parts"]))
                    blocked = FORBIDDEN in stream
        if blocked:
            print("engellendi", flush=True)
            back = Packet(packet.version, packet.ip, packet.tcp[:12] + b"\x50" + packet.tcp[13:20], b"")
            ip, tcp = bytearray(back.ip), bytearray(back.tcp)
            half = 4 if packet.version == 4 else 16
            at = 12 if packet.version == 4 else 8
            ip[at:at + half], ip[at + half:at + 2 * half] = packet.dst, packet.src
            tcp[0:4] = tcp[2:4] + tcp[0:2]
            tcp[4:12] = tcp[8:12] + (packet.seq + len(packet.payload) & 0xFFFFFFFF).to_bytes(4, "big")
            tcp[13] = RST | ACK
            if packet.version == 4:
                ip[4:6] = b"\0\1"
            back = Packet(packet.version, bytes(ip), bytes(tcp), b"")
            sender.send(back, back.build(ttl=60))
        queue.verdict(identity, 0 if blocked and MODE_FILE.read_text().strip() != "pasif" else 1)


if __name__ == "__main__":
    server(sys.argv[2]) if sys.argv[1] == "server" else dpi()
