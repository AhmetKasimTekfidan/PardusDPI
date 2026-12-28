#!/bin/sh
# Arayüzü sanal ekranda normal kullanıcıyla açar, trafik üretir, görüntü alır (root)
export DISPLAY=:9 NO_AT_BRIDGE=1 LANG=C.UTF-8
pkill Xvfb; sleep 1
setsid Xvfb :9 -screen 0 1240x780x24 >/dev/null 2>&1 < /dev/null &
sleep 4; echo arama > /tmp/dpi_mode; pardusdpi sifirla; pardusdpi baslat
cat > /tmp/trafik.sh <<'T'
hit() { curl -sk -o /dev/null --max-time 8 --resolve "$1:443:203.0.113.1" --resolve "$1:80:203.0.113.1" "$2://$1$3"; }
while :; do
  for s in www.pardus.org.tr haber.test video.test forum.test okul.test; do hit $s https / & sleep 0.4; done
  hit video.test https /buyuk & hit haber.test http / & sleep 1; hit engelli.test https / & getent ahostsv4 serbest.test >/dev/null; sleep 3
done
T
su test -c 'setsid sh /tmp/trafik.sh >/dev/null 2>&1 < /dev/null &'
curl -sk -o /dev/null --max-time 8 --resolve baskakullanici.test:443:203.0.113.1 https://baskakullanici.test/
su test -c 'setsid dbus-run-session -- pardusdpi-gui > /tmp/gui.log 2>&1 < /dev/null &'
sleep 75
