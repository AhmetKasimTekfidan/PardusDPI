#!/bin/sh
# Arayüzü 1366x768 ekranda yönetici olarak açar, her sekmeyi görüntüler (root)
pkill -f pardusdpi-gui; pkill Xvfb; sleep 1; rm -f /tmp/gui.log
export DISPLAY=:9 NO_AT_BRIDGE=1 LANG=C.UTF-8
setsid Xvfb :9 -screen 0 1366x768x24 >/dev/null 2>&1 < /dev/null &
sleep 3; setsid dbus-run-session -- pardusdpi-gui > /tmp/gui.log 2>&1 < /dev/null &
sleep 25
n=1; for x in 75 330 458 586 715; do xdotool mousemove $x 72 click 1; sleep 3; import -window root /tmp/tab_$n.png; n=$((n+1)); done
cat /tmp/gui.log; pardusdpi test engelli.test
# "Çalışan yöntemi bul" düğmesi
xdotool mousemove 330 72 click 1; sleep 2; xdotool mousemove 601 344 click 1; xdotool type engelli.test; sleep 1
xdotool mousemove 768 390 click 1; sleep 40; import -window root /tmp/tab_6.png
xdotool mousemove 75 72 click 1; sleep 12; import -window root /tmp/tab_7.png
pardusdpi goster | grep preset; cat /tmp/gui.log
