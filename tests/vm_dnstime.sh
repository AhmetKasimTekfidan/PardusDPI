#!/bin/sh
# Gerçek ağda ad çözme ve bağlanma süresi (root)
t() { for s in www.pardus.org.tr www.debian.org; do resolvectl flush-caches; curl -sS -o /dev/null -w "$1 $s dns=%{time_namelookup} toplam=%{time_total}\n" --max-time 40 https://$s/; done; }
resolvectl dns; ip -6 route show default
systemctl stop pardusdpi; t kapali
pardusdpi sifirla; systemctl start pardusdpi; t varsayilan
pardusdpi goster | sed 's/"dnsv6_addr": .*/"dnsv6_addr": "",/' | pardusdpi ayarla --json; t v6-dns-red
