#!/bin/sh
# DNS yönlendirme, yöntem bulma ve yükleme hızı
head -c 2000000 /dev/zero > /tmp/govde
up() { curl -sS -o /dev/null -w "$1 %{time_total}\n" --resolve engelli.test:80:203.0.113.1 --resolve serbest.test:80:203.0.113.1 --data-binary @/tmp/govde -H Expect: http://$2.test/; }
resolvectl dns v0 198.51.100.53; resolvectl domain v0 '~.'
systemctl stop pardusdpi; ip route add 198.51.100.53 via 198.51.100.1 2>/dev/null
ip -n d route add 198.51.100.53 via 203.0.113.1; ip -n s addr add 198.51.100.53/32 dev v3
resolvectl flush-caches
for i in 1 2; do up "yukleme kapali" serbest; done
pardusdpi sifirla; pardusdpi baslat; sleep 1
for i in 1 2; do up "yukleme acik" serbest; done
echo paket > /tmp/dpi_mode
getent ahostsv4 engelli.test | head -1; pardusdpi test engelli.test
echo arama > /tmp/dpi_mode
pardusdpi test engelli.test
pardusdpi bul engelli.test; pardusdpi goster | grep preset
pardusdpi ayarla -9 --set-ttl 4; pardusdpi goster | grep -E 'preset|set_ttl|dns_addr'
pardusdpi sifirla; pardusdpi goster | grep -E 'preset|dns_addr'
