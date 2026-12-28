#!/bin/sh
# Test makinesinde ağı kurar: bu makine -> DPI yönlendiricisi (d) -> sunucu (s)
set -e
W=/tmp/dpisim; mkdir -p $W; HERE=$(dirname "$(readlink -f "$0")")
openssl req -x509 -newkey rsa:2048 -nodes -days 30 -keyout $W/key.pem -out $W/cert.pem \
  -subj /CN=engelli.test -addext "subjectAltName=DNS:engelli.test,DNS:serbest.test" 2>/dev/null
cp $W/cert.pem /usr/local/share/ca-certificates/dpisim.crt; update-ca-certificates >/dev/null 2>&1
ip netns add d; ip netns add s
ip link add v0 type veth peer name v1 netns d
ip -n d link add v2 type veth peer name v3 netns s
ip addr add 198.51.100.2/24 dev v0; ip addr add 2001:db8:1::2/64 dev v0 nodad
ip -n d addr add 198.51.100.1/24 dev v1; ip -n d addr add 2001:db8:1::1/64 dev v1 nodad
ip -n d addr add 203.0.113.254/24 dev v2; ip -n d addr add 2001:db8:2::fe/64 dev v2 nodad
ip -n s addr add 203.0.113.1/24 dev v3; ip -n s addr add 2001:db8:2::1/64 dev v3 nodad
ip -n s addr add 77.88.8.8/32 dev v3; ip -n s addr add 2a02:6b8::feed:ff/128 dev v3 nodad
ip link set v0 up
for n in d s; do ip -n $n link set lo up; done
ip -n d link set v1 up; ip -n d link set v2 up; ip -n s link set v3 up
ethtool -K v0 tx off >/dev/null 2>&1 || true
ip netns exec d sysctl -qw net.ipv4.ip_forward=1 net.ipv6.conf.all.forwarding=1
ip route add 203.0.113.0/24 via 198.51.100.1; ip route add 77.88.8.8 via 198.51.100.1 src 198.51.100.2
ip route add 2001:db8:2::/64 via 2001:db8:1::1; ip route add 2a02:6b8::feed:ff via 2001:db8:1::1
ip -n d route add 77.88.8.8 via 203.0.113.1; ip -n d route add 2a02:6b8::feed:ff via 2001:db8:2::1
ip -n s route add default via 203.0.113.254; ip -n s route add default via 2001:db8:2::fe
# Sistem çözümleyicisi de benzetim ağını kullansın
if command -v resolvectl >/dev/null; then
  resolvectl dns v0 198.51.100.53; resolvectl domain v0 '~.'
else
  echo 'nameserver 198.51.100.53' > /etc/resolv.conf  # Pardus 25: systemd-resolved yok
fi
echo paket > /tmp/dpi_mode
ip netns exec d nft add table inet x
ip netns exec d nft add chain inet x p '{ type filter hook prerouting priority 0; }'
ip netns exec d nft add rule inet x p iifname v1 meta l4proto tcp queue num 100
ip netns exec d setsid python3 $HERE/dpi_sim.py dpi > $W/dpi.log 2>&1 &
ip netns exec s setsid python3 $HERE/dpi_sim.py server $W > $W/server.log 2>&1 &
sleep 4; cat $W/server.log $W/dpi.log
