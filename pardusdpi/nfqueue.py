"""Çekirdekle NFQUEUE (netlink) üzerinden konuşur, paketleri ham soketle gönderir."""
import errno
import socket
import struct
import sys

from .engine import DROP
from .packets import Packet

QUEUE = 200
MARK = 0x10000000  # motorun gönderdiği paketler yeniden kuyruğa alınmasın

NETLINK_NETFILTER = 12
SOL_NETLINK, NETLINK_NO_ENOBUFS = 270, 5
SO_MARK = 36
NLM_REQUEST, NLM_ACK = 1, 4
NLMSG_ERROR = 2
MSG_PACKET, MSG_VERDICT, MSG_CONFIG = 0x300, 0x301, 0x302
CFG_CMD, CFG_PARAMS, CFG_QUEUE_MAXLEN, CFG_MASK, CFG_FLAGS = 1, 2, 3, 4, 5
CMD_BIND, COPY_PACKET, FLAG_FAIL_OPEN, FLAG_UID = 1, 2, 1, 8
ATTR_PACKET_HDR, ATTR_VERDICT_HDR, ATTR_PAYLOAD, ATTR_UID = 1, 2, 10, 16
NF_DROP, NF_ACCEPT = 0, 1
HOOK_INPUT = 1


def attribute(kind, data):
    size = 4 + len(data)
    return struct.pack("=HH", size, kind) + data + b"\0" * (-size % 4)


def attributes(data):
    found, pos = {}, 0
    while pos + 4 <= len(data):
        size, kind = struct.unpack_from("=HH", data, pos)
        if size < 4:
            break
        found[kind & 0x3FFF] = data[pos + 4:pos + size]
        pos += size + (-size % 4)
    return found


class Queue:
    def __init__(self, number=QUEUE):
        self.number = number
        self.sock = socket.socket(socket.AF_NETLINK, socket.SOCK_RAW, NETLINK_NETFILTER)
        self.sock.bind((0, 0))
        self.sock.setsockopt(SOL_NETLINK, NETLINK_NO_ENOBUFS, 1)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4 << 20)
        self._configure(attribute(CFG_CMD, struct.pack("!BxH", CMD_BIND, socket.AF_INET)))
        self._configure(attribute(CFG_PARAMS, struct.pack("!IB", 0xFFFF, COPY_PACKET)))
        self._configure(attribute(CFG_QUEUE_MAXLEN, struct.pack("!I", 4096)))
        # Kuyruk dolarsa paketler atılmaz, değiştirilmeden geçer.
        # Kullanıcı kimliği, herkese yalnızca kendi bağlantılarını göstermek içindir.
        flags = struct.pack("!I", FLAG_FAIL_OPEN | FLAG_UID)
        self._configure(attribute(CFG_MASK, flags) + attribute(CFG_FLAGS, flags))

    def _message(self, kind, flags, body):
        header = struct.pack("!BBH", socket.AF_UNSPEC, 0, self.number)
        return struct.pack("=IHHII", 20 + len(body), kind, flags, 0, 0) + header + body

    def _configure(self, body):
        self.sock.send(self._message(MSG_CONFIG, NLM_REQUEST | NLM_ACK, body))
        while True:
            for kind, data in self._receive():
                if kind == NLMSG_ERROR:
                    code = -struct.unpack_from("=i", data)[0]
                    if code:
                        raise OSError(code, f"NFQUEUE açılamadı: {errno.errorcode.get(code, code)}")
                    return

    def _receive(self):
        data, pos = self.sock.recv(1 << 17), 0
        while pos + 16 <= len(data):
            size, kind = struct.unpack_from("=IH", data, pos)
            if size < 16:
                break
            yield kind, data[pos + 16:pos + size]
            pos += size + (-size % 4)

    def packets(self):
        """(kimlik, kanca, ham paket, kullanıcı) üretir."""
        while True:
            for kind, data in self._receive():
                if kind != MSG_PACKET:
                    continue
                found = attributes(data[4:])
                identity, _, hook = struct.unpack_from("!IHB", found[ATTR_PACKET_HDR])
                uid = int.from_bytes(found[ATTR_UID], "big") if ATTR_UID in found else None
                yield identity, hook, found.get(ATTR_PAYLOAD, b""), uid

    def verdict(self, identity, decision, payload=None):
        body = attribute(ATTR_VERDICT_HDR, struct.pack("!II", decision, identity))
        if payload is not None:
            body += attribute(ATTR_PAYLOAD, payload)
        self.sock.send(self._message(MSG_VERDICT, NLM_REQUEST, body))


class RawSender:
    def __init__(self):
        self.sockets = {}
        for version, family in ((4, socket.AF_INET), (6, socket.AF_INET6)):
            try:
                sock = socket.socket(family, socket.SOCK_RAW, socket.IPPROTO_RAW)
            except OSError as error:
                if version == 4 or error.errno != errno.EAFNOSUPPORT:
                    raise
                continue  # IPv6 sistemde kapalı
            sock.setsockopt(socket.SOL_SOCKET, SO_MARK, MARK)
            self.sockets[version] = sock

    def send(self, packet, raw):
        self.sockets[packet.version].sendto(raw, (packet.destination, 0))


def handle(queue, sender, engine, identity, hook, raw, uid):
    packet = Packet.parse(raw)
    if packet is None:
        queue.verdict(identity, NF_ACCEPT)
    elif hook == HOOK_INPUT:
        result = engine.inbound(packet)
        if result is DROP:
            queue.verdict(identity, NF_DROP)
        else:
            queue.verdict(identity, NF_ACCEPT, result)
    else:
        result = engine.outbound(packet, uid)
        if result is None:
            queue.verdict(identity, NF_ACCEPT)
            return
        for piece in result:
            sender.send(packet, piece)
        queue.verdict(identity, NF_DROP)


def run(engine, on_ready):
    queue, sender = Queue(), RawSender()
    on_ready()
    for identity, hook, raw, uid in queue.packets():
        try:
            handle(queue, sender, engine, identity, hook, raw, uid)
        except Exception as error:  # tek paketteki sorun interneti kesmemeli
            print(f"Paket değiştirilemedi, olduğu gibi geçirildi: {error!r}", file=sys.stderr)
            queue.verdict(identity, NF_ACCEPT)
