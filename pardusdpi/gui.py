"""PardusDPI grafik arayüzü (GTK 3)."""
import platform
import subprocess
import sys
import threading

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Pango  # noqa: E402

from . import VERSION, cli, settings as cfg  # noqa: E402
from .dashboard import (CYAN, GRAY, GREEN, NUMERIC, ORANGE, PINK, PURPLE, STATUS, Item, SiteTable,  # noqa: E402
                        card_strip, install_theme, number, performance_page, styled, text)
from .monitor import Monitor  # noqa: E402

COMMAND = "/usr/bin/pardusdpi"
CANCELLED = (126, 127)  # pkexec: kullanıcı parolayı girmedi

# (başlık, [(alan, etiket, GoodbyeDPI seçeneği)])
ADVANCED = [
    ("Engelleme yanıtları", [
        ("block_passive", "Pasif DPI yanıtlarını engelle", "-p"),
        ("ip_ids", "Engellenecek ek IP ID değerleri", "--ip-id"),
        ("block_quic", "QUIC / HTTP3'ü engelle", "-q")]),
    ("Parçalama", [
        ("https_frag", "HTTPS parça boyutu (0: kapalı)", "-e"),
        ("http_frag", "HTTP parça boyutu (0: kapalı)", "-f"),
        ("http_persistent_frag", "Sonraki HTTP istekleri (0: kapalı)", "-k"),
        ("http_persistent_nowait", "İlk parçanın onayını bekleme", "-n"),
        ("frag_by_sni", "Site adının önünden böl", "--frag-by-sni"),
        ("split_name", "Site adını ortasından böl", "yok, PardusDPI'ye özgü"),
        ("native_frag", "Paketi bölerek gönder", "--native-frag"),
        ("reverse_frag", "Parçaları ters sırada gönder", "--reverse-frag"),
        ("max_payload", "Bundan büyük sonraki HTTP paketlerini atla (0: kapalı)", "--max-payload")]),
    ("Sahte paketler", [
        ("set_ttl", "Sabit TTL (0: kapalı)", "--set-ttl"),
        ("auto_ttl", "TTL değerini otomatik bul", "--auto-ttl"),
        ("auto_ttl_a1", "Otomatik TTL: a1", "a1"),
        ("auto_ttl_a2", "Otomatik TTL: a2", "a2"),
        ("auto_ttl_max", "Otomatik TTL: en çok", "m"),
        ("min_ttl", "En az sunucu uzaklığı", "--min-ttl"),
        ("wrong_checksum", "Yanlış sağlama toplamı", "--wrong-chksum"),
        ("wrong_seq", "Yanlış sıra numarası", "--wrong-seq"),
        ("fake_sni", "Sahte site adları", "--fake-with-sni"),
        ("fake_hex", "Sahte paket içerikleri (hex)", "--fake-from-hex"),
        ("fake_gen", "Rastgele sahte paket sayısı", "--fake-gen"),
        ("fake_resend", "Her sahte paketi gönderme sayısı", "--fake-resend")]),
    ("HTTP başlıkları", [
        ("host_replace", "Host yerine hoSt yaz", "-r"),
        ("host_remove_space", "Host boşluğunu kaldır", "-s"),
        ("host_mix_case", "Alan adını karışık harfle yaz", "-m"),
        ("additional_space", "Ek boşluk (bazı siteleri bozabilir)", "-a"),
        ("http_all_ports", "HTTP'yi tüm portlarda ara", "-w")]),
    ("Portlar ve DNS", [
        ("extra_ports", "Ek TCP portları", "--port"),
        ("dns_addr", "IPv4 DNS adresi", "--dns-addr"),
        ("dns_port", "IPv4 DNS portu", "--dns-port"),
        ("dnsv6_addr", "IPv6 DNS adresi", "--dnsv6-addr"),
        ("dnsv6_port", "IPv6 DNS portu", "--dnsv6-port"),
        ("dns_verbose", "DNS yönlendirmelerini günlüğe yaz", "--dns-verb")]),
]


def heading(text):
    label = Gtk.Label(label=text, xalign=0)
    label.set_attributes(_bold())
    return label


def _bold(scale=1.0):
    attributes = Pango.AttrList()
    attributes.insert(Pango.attr_weight_new(Pango.Weight.BOLD))
    attributes.insert(Pango.attr_scale_new(scale))
    return attributes


class Window(Gtk.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="PardusDPI", default_width=1200, default_height=700)
        self.set_icon_name("pardusdpi")
        self.loading = False
        self.busy = False
        self.selected = None
        self.widgets = {}
        try:
            self.saved = cfg.load()
            problem = None
        except (OSError, ValueError) as error:
            self.saved, problem = cfg.default_settings(), f"Ayar dosyası okunamadı: {error}"

        self.stack = Gtk.Stack()
        performance, self.large_cards = performance_page()
        for name, title, page in (
                ("baglantilar", "Bağlantılar", self._monitor_page()),
                ("performans", "Performans", self._scrolled(performance)),
                ("yontem", "Yöntem", self._form(self._method_page())),
                ("siteler", "Site listesi", self._form(self._sites_page())),
                ("gelismis", "Gelişmiş", self._form(self._advanced_page())),
                ("hakkinda", "Hakkında", self._form(self._about_page()))):
            self.stack.add_titled(page, name, title)
        self.set_titlebar(self._header())

        tabs = styled(Gtk.StackSwitcher(stack=self.stack), "tabs")
        self.pane_button = styled(Gtk.ToggleButton(active=True, tooltip_text="Ayrıntı panelini göster"), "tool")
        self.pane_button.add(Gtk.Image.new_from_icon_name("view-dual-symbolic", Gtk.IconSize.BUTTON))
        self.pane_button.get_accessible().set_name("Ayrıntı paneli")
        self.pane_button.connect("toggled", lambda button: self.side.set_visible(button.get_active()))
        navigation = Gtk.Box(margin_start=6, margin_end=14)
        navigation.pack_start(tabs, False, False, 0)
        navigation.pack_end(self.pane_button, False, False, 0)
        self.stack.connect("notify::visible-child-name", self._on_page)

        box = styled(Gtk.Box(orientation=Gtk.Orientation.VERTICAL), "page")
        box.pack_start(navigation, False, False, 0)
        self.stack.set_margin_start(14)
        self.stack.set_margin_end(14)
        self.stack.set_margin_top(6)
        box.pack_start(self.stack, True, True, 0)
        box.pack_start(self._action_bar(), False, False, 0)
        box.pack_start(self._status_bar(), False, False, 0)
        self.add(box)

        self._show_settings(self.saved)
        self._refresh_status()
        self.show_all()
        self._on_page()
        self.message.set_text(problem or "")
        self.monitor = Monitor(lambda: GLib.idle_add(self._on_sample))
        GLib.timeout_add_seconds(3, self._refresh_status)

    # --- Çerçeve ---

    def _header(self):
        # Başlıksız HeaderBar pencerenin adını siler; görev çubuğu bu adı kullanır.
        header = Gtk.HeaderBar(title="PardusDPI", show_close_button=True)
        # Logo zaten başlıkta: Pardus'un düzenindeki ikinci simge gösterilmez.
        layout = Gtk.Settings.get_default().props.gtk_decoration_layout or ":close"
        header.set_decoration_layout(":".join(
            ",".join(item for item in side.split(",") if item not in ("icon", "menu"))
            for side in layout.split(":")))
        header.pack_start(Gtk.Image.new_from_icon_name("pardusdpi", Gtk.IconSize.DND))
        header.pack_start(text("PardusDPI", "brand"))
        self.search = Gtk.SearchEntry(placeholder_text="Site ara (Ctrl+F)", width_chars=44)
        self.search.connect("search-changed", self._on_search)
        header.set_custom_title(self.search)
        self.switch = Gtk.Switch(valign=Gtk.Align.CENTER, margin_end=8)
        self.switch.get_accessible().set_name("PardusDPI açık")
        self.switch.connect("state-set", self._on_switch)
        self.status = text()
        header.pack_end(self.switch)
        header.pack_end(self.status)
        keys = Gtk.AccelGroup()
        keys.connect(Gdk.KEY_f, Gdk.ModifierType.CONTROL_MASK, 0, lambda *_: self.search.grab_focus() or True)
        self.add_accel_group(keys)
        return header

    def _action_bar(self):
        self.message = Gtk.Label(xalign=0, wrap=True, selectable=True)
        self.spinner = Gtk.Spinner()
        self.apply_button = styled(Gtk.Button(label="Kaydet ve uygula"), "suggested-action")
        self.apply_button.connect("clicked", self._on_apply)
        bar = Gtk.Box(spacing=12, margin_start=18, margin_end=18, margin_top=8)
        bar.pack_start(self.spinner, False, False, 0)
        bar.pack_start(self.message, True, True, 0)
        bar.pack_end(self.apply_button, False, False, 0)
        return bar

    def _status_bar(self):
        bar = styled(Gtk.Box(spacing=24), "status")
        bar.pack_start(text(f"v{VERSION}", "pill", valign=Gtk.Align.CENTER), False, False, 0)
        self.summary = Gtk.Label(use_markup=True, xalign=0)
        bar.pack_start(self.summary, True, True, 0)
        pause = styled(Gtk.ToggleButton(label="Duraklat", tooltip_text="Grafiklerin güncellenmesini durdur"), "tool")
        pause.connect("toggled", self._on_pause)
        bar.pack_end(pause, False, False, 0)
        self.live = Gtk.Label(use_markup=True)
        bar.pack_end(self.live, False, False, 0)
        self._show_live(True)
        return bar

    def _show_live(self, running):
        color, label = (CYAN, "Her 1 sn güncellenir") if running else (GRAY, "Duraklatıldı")
        self.live.set_markup(f'<span foreground="{color}">●</span> {label}')

    def _monitor_page(self):
        strip, self.cards = card_strip()
        self.table = SiteTable(self._on_select)
        lower = styled(Gtk.Box(), "panel")
        lower.pack_start(self.table, True, True, 0)
        self.side = styled(self._scrolled(self._side_pane()), "split")
        self.side.set_size_request(340, -1)
        lower.pack_end(self.side, False, False, 0)
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        page.pack_start(strip, False, False, 0)
        page.pack_start(lower, True, True, 0)
        return page

    def _side_pane(self):
        pane = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=20, margin=18)
        title = Gtk.Box(spacing=14)
        self.side_icon = Gtk.Image.new_from_icon_name("computer-symbolic", Gtk.IconSize.DND)
        self.side_title = text("Bu bilgisayar", "title", ellipsize=Pango.EllipsizeMode.MIDDLE)
        title.pack_start(self.side_icon, False, False, 0)
        title.pack_start(self.side_title, True, True, 0)
        pane.pack_start(title, False, False, 0)
        pane.pack_start(text("Ayrıntılarını görmek için tablodan bir site seçin. Site adları yalnızca "
                             "bellekte tutulur ve servis kapanınca silinir.",
                             "tips", "dim", wrap=True, max_width_chars=34), False, False, 0)

        self.general = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=20)
        self.items = {
            "servis": Item("Servis", "system-shutdown-symbolic", CYAN),
            "yontem": Item("Yöntem", "preferences-system-symbolic", PURPLE),
            "dns": Item("DNS", "network-server-symbolic", ORANGE),
            "liste": Item("Kapsam", "view-list-symbolic", GREEN),
            "sistem": Item("Sistem", "computer-symbolic", PINK)}
        for item in self.items.values():
            self.general.pack_start(item, False, False, 0)
        pane.pack_start(self.general, False, False, 0)

        self.site_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=20, no_show_all=True)
        self.site_items = {
            "durum": Item("Durum", "network-transmit-receive-symbolic", CYAN),
            "sayi": Item("Bağlantı", "network-wired-symbolic", PURPLE),
            "paket": Item("Paketler", "view-list-symbolic", ORANGE)}
        for item in self.site_items.values():
            self.site_box.pack_start(item, False, False, 0)
            item.show_all()
        probe = styled(Gtk.Button(label="Bu siteyi dene", visible=True), "tool")
        probe.connect("clicked", self._on_probe_selected)
        self.site_box.pack_start(probe, False, False, 0)
        pane.pack_start(self.site_box, False, False, 0)
        return pane

    # --- Canlı veri ---

    def _on_sample(self):
        for card in (*self.cards, *self.large_cards):
            card.update(self.monitor)
        state = self.monitor.state
        self.table.update(state)
        self._show_side()
        totals = state["totals"] if state else {}
        parts = [("Çalışma süresi", self._duration(state["uptime"]) if state else "–"),
                 ("Bağlantı", number(totals.get("connections", 0))),
                 ("Parça", number(totals.get("pieces", 0))),
                 ("Sahte paket", number(totals.get("fakes", 0))),
                 ("DNS", number(totals.get("dns", 0)))]
        self.summary.set_markup("      ".join(
            f'{name} <span foreground="#e9eaec">{value}</span>' for name, value in parts))

    @staticmethod
    def _duration(seconds):
        days, hours, minutes = seconds // 86400, seconds // 3600 % 24, seconds // 60 % 60
        if days:
            return f"{days} gün {hours} sa"
        return f"{hours} sa {minutes} dk" if hours else f"{minutes} dk {seconds % 60} sn"

    def _show_side(self):
        site = self.table.sites.get(self.selected)
        self.general.set_visible(not site)
        self.site_box.set_visible(bool(site))
        self.side_title.set_text(site["host"] if site else "Bu bilgisayar")
        self.side_icon.set_from_icon_name("network-workgroup-symbolic" if site else "computer-symbolic",
                                          Gtk.IconSize.DND)
        if site:
            speed = f"Son yanıt süresi {number(site['ms'])} ms" if site["ms"] else "Henüz yanıt süresi yok"
            self.site_items["durum"].set(STATUS[site["status"]], speed)
            self.site_items["sayi"].set(number(site["connections"]),
                                        f"{site['protocol']} · son görülme: {NUMERIC[4][2](site['age'])}")
            touched = f"{number(site['fakes'])} sahte paket gönderildi" if site["touched"] else \
                "Site listesinde olmadığı için değiştirilmedi"
            self.site_items["paket"].set(f"{number(site['pieces'])} parça", touched)
            return
        saved = self.saved
        self.items["servis"].set(*self.service_text)
        label = cfg.PRESETS[saved.preset][0] if saved.preset in cfg.PRESETS else "Özel"
        methods = [name for enabled, name in (
            (saved.splits_packets, "paketi böler"), (saved.shrinks_window, "pencereyi küçültür"),
            (saved.reverse_frag, "ters sırada gönderir"), (saved.sends_fakes, "sahte paket ekler"),
            (saved.block_quic, "QUIC'i kapatır"), (saved.block_passive, "sahte yanıtları atar")) if enabled]
        summary = ", ".join(methods)
        self.items["yontem"].set(label, summary[:1].upper() + summary[1:])
        choice = self._dns_choice(saved)
        self.items["dns"].set(cfg.DNS_CHOICES[choice][0] if choice else "Özel",
                              f"{saved.dns_addr}:{saved.dns_port} · şifresiz" if saved.dns_addr else "Sistem ayarı kullanılır")
        self.items["liste"].set(f"{len(saved.hosts)} site" if saved.blacklist else "Tüm siteler",
                                "Yalnızca listedekiler" if saved.blacklist else "Liste kullanılmıyor")
        self.items["sistem"].set(GLib.get_os_info("PRETTY_NAME") or "Linux", f"Çekirdek {platform.release()}")

    def _on_select(self, host):
        # Tablo güncellenirken seçim kaybolursa ayrıntılar kendiliğinden kapanır.
        self.selected = host
        if hasattr(self, "monitor"):
            self._show_side()

    def _on_search(self, entry):
        self.stack.set_visible_child_name("baglantilar")
        self.table.set_query(entry.get_text())

    def _on_pause(self, button):
        self.monitor.paused = button.get_active()
        self._show_live(not button.get_active())

    def _on_page(self, *_):
        name = self.stack.get_visible_child_name()
        self.pane_button.set_visible(name == "baglantilar")
        self.apply_button.set_visible(name in ("yontem", "siteler", "gelismis"))

    def _on_probe_selected(self, _button):
        self.site.set_text(self.selected or "")
        self.stack.set_visible_child_name("yontem")
        self._on_test(None)

    # --- Sayfalar ---

    @staticmethod
    def _scrolled(child):
        window = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        window.add(child)
        return window

    @staticmethod
    def _page():
        return Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=18)

    def _form(self, page):
        """Ayar sayfasını ortalanmış, okunabilir genişlikte bir panele yerleştirir."""
        page.set_size_request(640, -1)
        page.set_halign(Gtk.Align.CENTER)
        return styled(self._scrolled(page), "panel", "form")

    def _about_page(self):
        page = self._page()
        page.pack_start(heading(f"PardusDPI {VERSION}"), False, False, 0)
        for line in ("GoodbyeDPI yöntemlerinin Pardus için yeniden yazımı. Eğitim ve test amaçlıdır.",
                     "VPN değildir: IP adresinizi gizlemez ve IP düzeyindeki engelleri aşmaz.",
                     "Şifreli içerik çözülmez. Bağlantı kayıtları diske yazılmaz; her kullanıcı "
                     "yalnızca kendi bağlantılarını görür."):
            page.pack_start(Gtk.Label(label=line, xalign=0, wrap=True), False, False, 0)
        return page

    def _method_page(self):
        page = self._page()
        self.preset = Gtk.ComboBoxText()
        for name, (label, _) in cfg.PRESETS.items():
            self.preset.append(name, label)
        self.preset.append("ozel", "Özel (Gelişmiş sekmesi)")
        self.preset.connect("changed", self._on_preset)
        self._labelled(page, "_Yöntem", self.preset)

        self.dns = Gtk.ComboBoxText()
        for name, (label, _) in cfg.DNS_CHOICES.items():
            self.dns.append(name, label)
        self.dns.append("ozel", "Özel (Gelişmiş sekmesi)")
        self.dns.connect("changed", self._on_dns)
        self._labelled(page, "_DNS", self.dns)
        page.pack_start(Gtk.Label(
            label="DNS seçiliyken site adı sorguları şifresiz olarak o sağlayıcıya gider.",
            xalign=0, wrap=True), False, False, 0)

        self.site = Gtk.Entry(placeholder_text="ornek.com", activates_default=False)
        self.site.connect("activate", self._on_test)
        self._labelled(page, "_Site denemesi", self.site)
        self.test_button = Gtk.Button(label="Siteyi dene")
        self.test_button.connect("clicked", self._on_test)
        self.find_button = Gtk.Button(label="Çalışan yöntemi bul")
        self.find_button.connect("clicked", self._on_find)
        buttons = Gtk.Box(spacing=12, homogeneous=True)
        buttons.pack_start(self.test_button, True, True, 0)
        buttons.pack_start(self.find_button, True, True, 0)
        page.pack_start(buttons, False, False, 0)

        self.output = Gtk.Label(xalign=0, yalign=0, wrap=True, selectable=True)
        page.pack_start(self.output, True, True, 0)
        return page

    @staticmethod
    def _labelled(page, text, widget):
        label = Gtk.Label(label=text, use_underline=True, xalign=0, mnemonic_widget=widget)
        label.set_attributes(_bold())
        page.pack_start(label, False, False, 0)
        page.pack_start(widget, False, False, 0)

    def _sites_page(self):
        page = self._page()
        self._option(page, "blacklist", "Yalnızca aşağıdaki sitelere uygula", "--blacklist")
        self._option(page, "allow_no_sni", "Adı okunamayan bağlantılara da uygula", "--allow-no-sni")
        page.pack_start(Gtk.Label(
            label="Her satıra bir site yazın. Alt alan adları kendiliğinden eklenir.",
            xalign=0, wrap=True), False, False, 0)
        self.hosts = Gtk.TextView(monospace=True, top_margin=8, left_margin=8)
        self.hosts.get_accessible().set_name("Site listesi")
        self.hosts.get_buffer().connect("changed", self._on_edit)
        frame = Gtk.Frame()
        frame.add(self._scrolled(self.hosts))
        page.pack_start(frame, True, True, 0)
        return page

    def _advanced_page(self):
        page = self._page()
        for title, options in ADVANCED:
            page.pack_start(heading(title), False, False, 0)
            for name, label, flag in options:
                self._option(page, name, label, flag)
        return page

    def _option(self, page, name, text, flag):
        value = getattr(cfg.Settings(), name)
        if isinstance(value, bool):
            widget = Gtk.Switch(valign=Gtk.Align.CENTER)
            widget.connect("notify::active", self._on_edit, name)
        elif isinstance(value, int):
            low, high = cfg.RANGES[name]
            widget = Gtk.SpinButton.new_with_range(low, high, 1)
            widget.connect("value-changed", self._on_edit, name)
        else:
            widget = Gtk.Entry(width_chars=22)
            if isinstance(value, list):
                widget.set_placeholder_text("virgülle ayırın")
            widget.connect("changed", self._on_edit, name)
        self.widgets[name] = widget
        label = Gtk.Label(label=text, xalign=0, wrap=True, mnemonic_widget=widget)
        row = Gtk.Box(spacing=12, tooltip_text=f"GoodbyeDPI: {flag}")
        row.pack_start(label, True, True, 0)
        row.pack_end(widget, False, False, 0)
        page.pack_start(row, False, False, 0)

    # --- Ayarları göster / oku ---

    def _show_settings(self, settings):
        self.loading = True
        for name, widget in self.widgets.items():
            value = getattr(settings, name)
            if isinstance(widget, Gtk.Switch):
                widget.set_active(value)
            elif isinstance(widget, Gtk.SpinButton):
                widget.set_value(value)
            else:
                widget.set_text(", ".join(map(str, value)) if isinstance(value, list) else value)
        self.hosts.get_buffer().set_text("\n".join(settings.hosts))
        self.preset.set_active_id(settings.preset)
        self.dns.set_active_id(self._dns_choice(settings) or "ozel")
        self.loading = False
        self._update_apply()

    @staticmethod
    def _dns_choice(settings):
        """Ayarlara uyan hazır DNS seçeneğinin adı; özel ayarda None."""
        for name, (_, values) in cfg.DNS_CHOICES.items():
            if all(getattr(settings, key) == value for key, value in values.items()):
                return name
        return None

    def _read_settings(self):
        """Arayüzdeki değerler; geçersiz girişte ValueError."""
        values, default = {}, cfg.Settings()
        for name, widget in self.widgets.items():
            if isinstance(widget, Gtk.Switch):
                values[name] = widget.get_active()
            elif isinstance(widget, Gtk.SpinButton):
                values[name] = widget.get_value_as_int()
            elif isinstance(getattr(default, name), list):
                parts = [part.strip() for part in widget.get_text().split(",") if part.strip()]
                values[name] = [int(p) for p in parts] if name in ("extra_ports", "ip_ids") else parts
            else:
                values[name] = widget.get_text().strip()
        buffer = self.hosts.get_buffer()
        text = buffer.get_text(*buffer.get_bounds(), False)
        return cfg.validate(cfg.Settings(preset=self.preset.get_active_id(),
                                         hosts=cfg.parse_host_lines(text), **values))

    def _update_apply(self):
        try:
            changed = self._read_settings() != self.saved
        except ValueError:
            changed = True  # hata, kaydetmeye basınca gösterilir
        self.apply_button.set_sensitive(changed and not self.busy)

    # --- Olaylar ---

    def _on_edit(self, *args):
        if self.loading:
            return
        name = args[-1] if isinstance(args[-1], str) else "hosts"
        self.loading = True
        if name not in cfg.INDEPENDENT:
            self.preset.set_active_id("ozel")
        elif name.startswith("dns"):
            self.dns.set_active_id("ozel")
        self.loading = False
        self._update_apply()

    def _on_preset(self, _combo):
        name = self.preset.get_active_id()
        if self.loading:
            return
        if name == "ozel":
            self._update_apply()
            return
        try:
            current = self._read_settings()
        except ValueError:
            current = self.saved
        self._show_settings(cfg.with_preset(current, name))

    def _on_dns(self, _combo):
        name = self.dns.get_active_id()
        if self.loading or name == "ozel":
            return
        self.loading = True
        for key, value in cfg.DNS_CHOICES[name][1].items():
            widget = self.widgets[key]
            widget.set_value(value) if isinstance(value, int) else widget.set_text(value)
        self.loading = False
        self._update_apply()

    def _on_switch(self, _switch, active):
        if not self.loading:
            text = "Açılıyor…" if active else "Kapatılıyor…"
            self._run_privileged(["baslat" if active else "durdur"], text)
        return True  # görünen durumu her zaman gerçek servis durumu belirler

    def _on_apply(self, _button):
        try:
            chosen = self._read_settings()
        except ValueError as error:
            self.message.set_text(f"Geçersiz ayar: {error}")
            return

        def done(code):
            if code == 0:
                self.saved = chosen
                self.message.set_text("Ayarlar kaydedildi.")
        self._run_privileged(["ayarla", "--json"], "Kaydediliyor…", done, cfg.to_json(chosen))

    def _site_name(self):
        try:
            return cli.clean_site(self.site.get_text())
        except ValueError:
            self.output.set_text("Önce geçerli bir site adı yazın.")
            self.site.grab_focus()
            return None

    def _on_test(self, _widget):
        site = self._site_name()
        if not site or self.busy:
            return
        self._set_busy(True, "Deneniyor…")

        def work():
            success, message = cli.test_site(site)
            GLib.idle_add(finish, f"{'✓' if success else '✗'} {site}: {message}")

        def finish(text):
            self.output.set_text(text)
            self._set_busy(False, "")
        threading.Thread(target=work, daemon=True).start()

    def _on_find(self, _button):
        site = self._site_name()
        if not site:
            return
        self.output.set_text("")

        def done(_code):
            self.saved = cfg.load()
            self._show_settings(self.saved)
        self._run_privileged(["bul", site], "Yöntemler deneniyor, bir iki dakika sürebilir…", done,
                             show_output=True)

    # --- Arka plan işleri ---

    def _set_busy(self, busy, text):
        self.busy = busy
        self.message.set_text(text)
        for widget in (self.switch, self.test_button, self.find_button):
            widget.set_sensitive(not busy)
        self.spinner.start() if busy else self.spinner.stop()
        self._update_apply()

    def _run_privileged(self, arguments, text, done=None, stdin=None, show_output=False):
        """Komutu pkexec ile çalıştırır; parola ekranını sistem gösterir."""
        if self.busy:
            return
        self._set_busy(True, text)

        def work():
            lines = []
            try:
                process = subprocess.Popen(["pkexec", COMMAND, *arguments], text=True,
                                           stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                           stderr=subprocess.STDOUT)
                if stdin:
                    process.stdin.write(stdin)
                process.stdin.close()
                for line in process.stdout:
                    lines.append(line.rstrip())
                    if show_output:
                        GLib.idle_add(self.output.set_text, "\n".join(lines))
                code = process.wait()
            except OSError as error:
                code, lines = 1, [str(error)]
            GLib.idle_add(finish, code, lines)

        def finish(code, lines):
            self._set_busy(False, "")
            if code in CANCELLED:
                self.message.set_text("İşlem iptal edildi.")
            elif code and not show_output:
                self.message.set_text("\n".join(lines[-3:]) or "İşlem başarısız oldu.")
            if done and code not in CANCELLED:
                done(code)
            self._refresh_status()
            self._update_apply()
        threading.Thread(target=work, daemon=True).start()

    def _refresh_status(self):
        active = cli.is_active()
        enabled = cli.systemctl("is-enabled", "--quiet", cli.SERVICE) == 0
        self.loading = True
        self.switch.set_active(active)
        self.switch.set_state(active)
        self.loading = False
        self.status.set_text("Açık" if active else "Kapalı")
        if active and enabled:
            hint = "Bilgisayar her açıldığında kendiliğinden çalışır."
        elif active:
            hint = "Yalnızca bu oturumda çalışıyor."
        else:
            hint = "Bağlantılar değiştirilmeden gidiyor."
        self.service_text = ("Çalışıyor" if active else "Kapalı", hint)
        return True


class Application(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="tr.org.pardusdpi", flags=Gio.ApplicationFlags.FLAGS_NONE)

    def do_activate(self):
        install_theme()
        (self.get_active_window() or Window(self)).present()


def main():
    return Application().run(sys.argv[:1])
