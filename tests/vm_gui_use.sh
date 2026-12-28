#!/bin/sh
# vm_gui.sh ile açılan arayüzün düğmelerini kullanır (root)
export DISPLAY=:9
click() { xdotool mousemove $1 $2 click 1; sleep 1.5; }
shot() { import -window root /tmp/gui_$1.png; }
echo arama > /tmp/dpi_mode; pardusdpi sifirla
click 522 91; sleep 14; echo "anahtar: $(systemctl is-active pardusdpi) $(systemctl is-enabled pardusdpi)"
click 280 363; xdotool type engelli.test; sleep 1
click 418 408; sleep 45; shot 2; pardusdpi goster | grep preset
click 150 408; sleep 8; shot 3
click 378 27; sleep 1; shot 4
click 522 193; sleep 1; click 485 642; sleep 14; shot 5; pardusdpi goster | grep -E 'preset|block_quic|block_passive'
click 258 27; sleep 1; shot 6
cat /tmp/gui.log | grep -iE 'error|trace|critical'
