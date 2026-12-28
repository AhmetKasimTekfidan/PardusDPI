#!/bin/sh
# DPI benzetimini güncel kodla yeniden başlatır
pkill -f 'dpi_sim.py dpi'; sleep 1
ip netns exec d setsid python3 "$(dirname "$(readlink -f "$0")")/dpi_sim.py" dpi > /tmp/dpi.log 2>&1 < /dev/null &
sleep 5; cat /tmp/dpi.log
