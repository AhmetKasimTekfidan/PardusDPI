#!/bin/sh
# Açık arayüzün sekmelerini ve seçimini görüntüler
export DISPLAY=:9
click() { xdotool mousemove $1 $2 click 1; sleep 3; }
shot() { import -window root /tmp/gui_$1.png; }
shot 1; click 300 420; shot 2
click 160 78; shot 3; click 260 78; shot 4
cat /tmp/gui.log; journalctl -u pardusdpi -b -o cat --no-pager | tail -5
python3 - <<'P'
import sys; sys.path.insert(0, "/usr/lib/pardusdpi")
from pardusdpi import stats
d = stats.read(); print("root:", d["totals"], [s["host"] for s in d["sites"]])
P
su test -c 'python3 -c "
import sys; sys.path.insert(0, \"/usr/lib/pardusdpi\")
from pardusdpi import stats
print(\"test:\", [(s[\"host\"], s[\"status\"], s[\"ms\"]) for s in stats.read()[\"sites\"]])"'
