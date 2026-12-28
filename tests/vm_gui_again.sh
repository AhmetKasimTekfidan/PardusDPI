#!/bin/sh
# Trafik sürerken arayüzü yeniden açar
pkill -f pardusdpi-gui; rm -f /tmp/gui.log
su test -c 'DISPLAY=:9 NO_AT_BRIDGE=1 LANG=C.UTF-8 setsid dbus-run-session -- pardusdpi-gui > /tmp/gui.log 2>&1 < /dev/null &'
sleep ${1:-45}
