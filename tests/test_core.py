import unittest
from dataclasses import replace

from pardusdpi import rules, settings as cfg
from pardusdpi.engine import DROP, Engine
from pardusdpi.packets import ACK, PSH, RST, SYN, HttpRequest, Packet, checksum, find_sni, make_client_hello

HELLO = make_client_hello("ornek.example.com")
NAME = b"ornek.example.com"
REQUEST = (b"GET /yol HTTP/1.1\r\nHost: Example.com\r\nUser-Agent: test\r\n\r\n")


def packet(payload=b"", v6=False, seq=100000, flags=ACK | PSH, sport=40000, dport=443, ttl=64, ip_id=7):
    """sport 80/443 ise sunucudan gelen, değilse sunucuya giden paket."""
    reply = sport in (80, 443)
    tcp = (sport.to_bytes(2, "big") + dport.to_bytes(2, "big") + seq.to_bytes(4, "big")
           + (500).to_bytes(4, "big") + bytes([0x50, flags]) + b"\xff\xff\0\0\0\0")
    size = len(tcp) + len(payload)
    if v6:
        ip = (b"\x60\0\0\0" + size.to_bytes(2, "big") + bytes([6, ttl])
              + bytes(15) + (b"\2" if reply else b"\1") + bytes(15) + (b"\1" if reply else b"\2"))
    else:
        ip = (b"\x45\0" + (20 + size).to_bytes(2, "big") + ip_id.to_bytes(2, "big") + b"\x40\0"
              + bytes([ttl, 6]) + b"\0\0" + bytes([203, 0, 113, 1, 198, 51, 100, 1] if reply
                                                        else [198, 51, 100, 1, 203, 0, 113, 1]))
    return Packet.parse(Packet.parse(ip + tcp + payload).build())


def tcp_valid(raw):
    p = Packet.parse(raw)
    size = len(p.tcp) + len(p.payload)
    pseudo = p.src + p.dst + (b"\0\6" + size.to_bytes(2, "big") if p.version == 4
                              else size.to_bytes(4, "big") + b"\0\0\0\6")
    return checksum(pseudo + p.tcp + p.payload) == 0


def received(raws, start=100000):
    """Gerçek sunucunun birleştireceği veri: sahteler elenir, parçalar sıralanır."""
    pieces = {}
    for raw in raws:
        p = Packet.parse(raw)
        if tcp_valid(raw) and p.ttl == 64 and p.seq >= start:
            pieces[p.seq] = p.payload
    data = b""
    for seq in sorted(pieces):
        assert seq == start + len(data)
        data += pieces[seq]
    return data


def engine(**options):
    return Engine(cfg.validate(cfg.Settings(**options)))


class PacketTests(unittest.TestCase):
    def test_build_is_valid_for_both_ip_versions(self):
        for v6 in (False, True):
            p = packet(b"abc", v6)
            self.assertTrue(tcp_valid(p.build()))
            self.assertFalse(tcp_valid(p.build(bad_checksum=True)))
            if not v6:
                self.assertEqual(checksum(p.build()[:20]), 0)

    def test_garbage_never_raises(self):
        raw = packet(HELLO).build()
        for size in range(0, len(raw), 3):
            Packet.parse(raw[:size])
        for size in range(len(HELLO)):
            find_sni(HELLO[:size])

    def test_http_disguise_keeps_length_and_meaning(self):
        options = ("host_replace", "host_remove_space", "host_mix_case", "additional_space")
        for request in (REQUEST, b"GET / HTTP/1.1\r\nUser-Agent: x\r\nHost: a.com\r\n\r\n"):
            for bits in range(16):
                chosen = cfg.Settings(**{o: bool(bits >> i & 1) for i, o in enumerate(options)})
                data = HttpRequest.parse(request).disguised(chosen)
                self.assertEqual(len(data), len(request))
                self.assertEqual(data.lower().replace(b" ", b""), request.lower().replace(b" ", b""))
        data = HttpRequest.parse(REQUEST).disguised(cfg.Settings(
            host_replace=True, host_remove_space=True, host_mix_case=True))
        self.assertIn(b"\r\nhoSt:eXaMpLe.cOm\r\nUser-Agent: test \r\n", data)


class EngineTests(unittest.TestCase):
    def test_every_preset_delivers_the_same_bytes(self):
        for name in cfg.PRESETS:
            for v6 in (False, True):
                e = Engine(cfg.with_preset(cfg.Settings(), name))
                e.inbound(packet(flags=SYN | ACK, v6=v6, sport=443, dport=40000, ttl=52))
                out = e.outbound(packet(HELLO, v6))
                self.assertEqual(received(out), HELLO, name)
                out = e.outbound(packet(REQUEST, v6, dport=80))
                self.assertEqual(received(out).lower().split(), REQUEST.lower().replace(b": e", b":e").split()
                                 if e.settings.host_remove_space else REQUEST.lower().split(), name)

    def test_reverse_order_and_split_position(self):
        out = engine(https_frag=2, reverse_frag=True).outbound(packet(HELLO))
        self.assertEqual([Packet.parse(r).payload for r in out], [HELLO[2:], HELLO[:2]])
        out = engine(frag_by_sni=True).outbound(packet(HELLO))
        self.assertTrue(Packet.parse(out[1]).payload.startswith(NAME))

    def test_split_name_hides_it_from_every_packet(self):
        e = engine(split_name=True, reverse_frag=True)
        for data, name, port in ((HELLO, NAME, 443), (REQUEST, b"Example.com", 80)):
            out = e.outbound(packet(data, dport=port))
            self.assertEqual(received(out), data)
            self.assertFalse(any(name in raw for raw in out))

    def test_hello_spread_over_two_packets(self):
        for size in (6, 100, len(HELLO) - 5):
            e = engine(frag_by_sni=True, reverse_frag=True, blacklist=True, hosts=["example.com"])
            self.assertEqual(e.outbound(packet(HELLO[:size])), [])
            out = e.outbound(packet(HELLO[size:], seq=100000 + size))
            self.assertEqual(received(out), HELLO)
            limit = max(size, len(HELLO) - size)
            self.assertTrue(all(len(Packet.parse(r).payload) <= limit for r in out))

    def test_retransmission_of_held_part_is_sent(self):
        e = engine(https_frag=2, native_frag=True)
        self.assertEqual(e.outbound(packet(HELLO[:100])), [])
        self.assertEqual(received(e.outbound(packet(HELLO[:100]))), HELLO[:100])
        self.assertIsNone(e.outbound(packet(HELLO[100:], seq=100100)))

    def test_fakes(self):
        e = engine(https_frag=2, native_frag=True, wrong_checksum=True, wrong_seq=True, fake_resend=2)
        out = [Packet.parse(r) for r in e.outbound(packet(HELLO))]
        self.assertEqual(len(out), 6)
        self.assertTrue(all(NAME not in p.payload for p in out[:4]))
        e = engine(https_frag=2, set_ttl=5, fake_hex=["abcd"], fake_sni=["pardus.org.tr"], fake_gen=3)
        self.assertEqual(len(e.outbound(packet(HELLO))), 6)

    def test_fake_ttl_never_reaches_server(self):
        for options in (dict(set_ttl=5), dict(auto_ttl=True)):
            for hops in range(0, 35):
                e = engine(https_frag=2, native_frag=True, **options)
                e.inbound(packet(flags=SYN | ACK, sport=443, dport=40000, ttl=64 - hops))
                p = packet(HELLO)
                self.assertLessEqual(e._fake_ttl(p), hops)

    def test_blacklist(self):
        e = engine(https_frag=2, native_frag=True, blacklist=True, hosts=["example.com"])
        self.assertIsNotNone(e.outbound(packet(HELLO)))
        self.assertIsNone(e.outbound(packet(make_client_hello("badexample.com"))))
        self.assertIsNone(e.outbound(packet(REQUEST.replace(b"Example", b"pardus"), dport=80)))

    def test_window_mode(self):
        e = engine(http_frag=2, https_frag=40)
        for port, size in ((80, 2), (443, 40)):
            raw = e.inbound(packet(flags=SYN | ACK, sport=port, dport=40000))
            self.assertEqual(int.from_bytes(Packet.parse(raw).tcp[14:16], "big"), size)
            self.assertTrue(tcp_valid(raw))

    def test_persistent_http(self):
        e = engine(http_frag=3, http_persistent_frag=2, native_frag=True, http_persistent_nowait=True)
        self.assertEqual(len(Packet.parse(e.outbound(packet(REQUEST, dport=80))[0]).payload), 3)
        out = e.outbound(packet(REQUEST, dport=80, seq=105000))
        self.assertEqual(Packet.parse(out[0]).payload, b"GE")
        self.assertEqual(received(out, 105000), REQUEST)
        e = engine(http_persistent_frag=2, native_frag=True)
        e.outbound(packet(REQUEST, dport=80))
        self.assertEqual(len(e.outbound(packet(REQUEST, dport=80, seq=105000))), 1)
        rest = e.outbound(packet(REQUEST[2:], dport=80, seq=105002))
        self.assertEqual(received(rest, 105002), REQUEST[2:])

    def test_max_payload_never_skips_the_first_request(self):
        """Yeni curl sürümleri başlığı ve gövdeyi tek pakette gönderir."""
        e = engine(split_name=True, native_frag=True, max_payload=1200)
        big = REQUEST.replace(b"GET", b"POST") + b"y" * 1300
        out = e.outbound(packet(big, dport=80))
        self.assertEqual(received(out), big)
        self.assertFalse(any(b"Example.com" in raw for raw in out))
        self.assertIsNone(e.outbound(packet(big, dport=80, seq=110000)))

    def test_passive_redirect(self):
        block = b"HTTP/1.1 302 Found\r\nLocation: http://uyari\r\nConnection: close\r\n\r\n"
        e = engine(block_passive=True, ip_ids=[54321])
        for ip_id, expected in ((0, DROP), (54321, DROP), (999, None)):
            self.assertIs(e.inbound(packet(block, sport=80, dport=40000, ip_id=ip_id)), expected)

    def test_unrelated_traffic_passes(self):
        e = Engine(cfg.default_settings())
        self.assertIsNone(e.outbound(packet(b"SSH-2.0")))
        self.assertIsNone(e.outbound(packet(b"\x17\x03\x03\0\1a")))
        self.assertIsNone(e.outbound(packet(flags=RST)))


class StatsTests(unittest.TestCase):
    def visit(self, e, host, sport, uid=1000):
        e.inbound(packet(flags=SYN | ACK, sport=443, dport=sport))
        return e.outbound(packet(make_client_hello(host), sport=sport), uid)

    def test_users_see_only_their_own_sites(self):
        e = engine(https_frag=2, native_frag=True, wrong_seq=True)
        self.visit(e, "a.com", 40000, 1000)
        self.visit(e, "b.com", 40001, 1001)
        names = lambda uid: [site["host"] for site in e.stats.snapshot(uid)["sites"]]
        self.assertEqual((names(1000), names(1001), names(1002)), (["a.com"], ["b.com"], []))
        self.assertEqual(names(0), ["a.com", "b.com"])
        totals = e.stats.snapshot(1002)["totals"]
        self.assertEqual((totals["connections"], totals["pieces"], totals["fakes"]), (2, 4, 2))

    def test_site_status(self):
        e = engine(https_frag=2, native_frag=True, block_passive=True)
        status = lambda: e.stats.snapshot(0)["sites"][0]["status"]
        reply = dict(sport=443, dport=40000)
        self.visit(e, "a.com", 40000)
        self.assertEqual(status(), "bekliyor")
        self.assertIs(e.inbound(packet(flags=RST, ip_id=1, **reply)), DROP)
        self.assertIsNone(e.inbound(packet(b"\x16\3\3", **reply)))
        e.inbound(packet(flags=RST, ip_id=999, **reply))  # yanıttan sonraki kapanış
        self.assertEqual(status(), "yanitladi")
        self.visit(e, "a.com", 40000)
        e.inbound(packet(flags=RST, ip_id=999, **reply))
        self.assertEqual(status(), "kesildi")
        self.assertEqual(e.stats.snapshot(0)["sites"][0]["connections"], 2)

    def test_refused_connection_is_not_hidden(self):
        e = engine(block_passive=True)
        self.assertIsNone(e.inbound(packet(flags=RST | ACK, ip_id=0, sport=443, dport=40000)))

    def test_window_mode_is_observed(self):
        e = engine(https_frag=2)
        e.outbound(packet(HELLO[:2]))
        e.outbound(packet(HELLO[2:], seq=100002))
        self.assertEqual(e.stats.snapshot(0)["sites"][0]["host"], NAME.decode())


class MonitorTests(unittest.TestCase):
    def test_rates_survive_service_restart(self):
        from pardusdpi.monitor import Monitor, network_bytes
        m = Monitor.__new__(Monitor)
        m.history = {name: [] for name in ("network", "connections", "pieces", "fakes", "dns")}
        m.rates, m.previous = dict.fromkeys(m.history, 0), None
        state = lambda n: {"totals": {"connections": n}}
        m.sample(0, (0, 0), state(10))
        m.sample(2, (4000, 2000), state(14))
        self.assertEqual((m.rates["connections"], m.rates["network"]), (2, 3000))
        m.sample(3, (4000, 2000), state(0))
        m.sample(4, (4000, 2000), None)
        m.sample(5, (4000, 2000), state(500))
        self.assertEqual(m.history["connections"], [0, 2, 0, 0, 0])
        text = "a\nb\n  lo: 9 0 0 0 0 0 0 0 9\n eth0: 5 0 0 0 0 0 0 0 7\n"
        self.assertEqual(network_bytes(text), (5, 7))


class SettingsTests(unittest.TestCase):
    def test_json_round_trip(self):
        for name in cfg.PRESETS:
            chosen = cfg.with_preset(cfg.default_settings(), name)
            self.assertEqual(cfg.from_json(cfg.to_json(chosen)), chosen)
            self.assertEqual(chosen.dns_addr, "77.88.8.8")

    def test_rejects_bad_values(self):
        for bad in ('[]', '{"x": 1}', '{"dns_addr": "1.1.1.1; drop"}', '{"set_ttl": 256}',
                    '{"set_ttl": "5"}', '{"hosts": ["a b"]}', '{"extra_ports": [70000]}',
                    '{"preset": "yok"}', '{"fake_hex": ["zz"]}'):
            with self.assertRaises(ValueError, msg=bad):
                cfg.from_json(bad)

    def test_goodbyedpi_options(self):
        s = cfg.parse_goodbyedpi("-5 --set-ttl 5 --dns-addr 77.88.8.8 --dns-port 1253".split())
        self.assertTrue(s.reverse_frag and not s.auto_ttl)
        self.assertEqual((s.set_ttl, s.https_frag, s.dns_port), (5, 2, 1253))
        s = cfg.parse_goodbyedpi("-9".split())
        self.assertEqual(s, cfg.with_preset(cfg.Settings(), "mod9"))
        s = cfg.parse_goodbyedpi("-e 40 --auto-ttl --max-payload --port 8443 --port 9000 --ip-id 1".split())
        self.assertEqual((s.min_ttl, s.max_payload, s.extra_ports), (3, 1200, [8443, 9000]))


class RuleTests(unittest.TestCase):
    def test_v4_only_dns_blocks_v6_leak(self):
        text = rules.build(replace(cfg.default_settings(), dnsv6_addr=""))
        self.assertIn("dnat ip to 77.88.8.8:1253", text)
        self.assertIn("ip6 daddr != ::1 meta l4proto { tcp, udp } th dport 53 reject", text)


if __name__ == "__main__":
    unittest.main()
