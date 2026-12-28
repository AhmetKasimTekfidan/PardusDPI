"""Koyu temalı izleme bileşenleri: grafikler, kartlar, bağlantı tablosu, yan panel."""
import colorsys
import math
import zlib

import cairo
import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Gdk, GLib, Gtk, Pango, PangoCairo  # noqa: E402

CSS = b"""
window, .page { background: #1d2023; color: #e9eaec; }
headerbar { background: #1d2023; border: none; box-shadow: none; min-height: 48px; color: #e9eaec; }
headerbar entry { background: #2a2d31; border: 1px solid #44484e; border-radius: 5px; color: #e9eaec; min-height: 32px; }
.brand { font-size: 15px; }
.tabs button { background: none; border: none; box-shadow: none; color: #a9adb4; padding: 8px 14px;
  border-radius: 0; border-bottom: 3px solid transparent; }
.tabs button:hover { color: #ffffff; }
.tabs button:checked { color: #ffffff; border-bottom-color: #41c7f5; }
.tabs button:focus, .tool:focus { outline: 1px solid #41c7f5; }
.tool { background: #2a2d31; border: 1px solid #3c4046; box-shadow: none; color: #e9eaec; border-radius: 5px; padding: 6px 9px; }
.tool:checked { color: #41c7f5; }
.panel { background: #25282c; border: 1px solid #3a3e44; border-radius: 9px; }
.split { border-left: 1px solid #3a3e44; }
.dim { color: #a0a4ab; }
.value { font-size: 30px; font-weight: 300; }
.title { font-size: 17px; }
.section { font-size: 15px; font-weight: bold; }
.tips { border: 1px dashed #4a4e55; border-radius: 6px; padding: 12px; }
.item-icon { border-radius: 7px; padding: 11px; }
.status { color: #a0a4ab; font-size: 12px; padding: 6px 18px; }
.pill { border: 1px solid #44484e; border-radius: 11px; padding: 2px 10px; }
treeview.view { background: #25282c; color: #e9eaec; }
treeview.view:selected { background: #2f5266; color: #ffffff; }
treeview.view header button { background: #25282c; border: none; border-bottom: 1px solid #3a3e44;
  box-shadow: none; color: #a0a4ab; padding: 8px 10px; }
treeview.view header button:hover { color: #ffffff; }
treeview.view.expander { color: #a0a4ab; }
.total { color: #ffffff; font-size: 15px; font-weight: normal; }
scrolledwindow, viewport { background: transparent; }
.form entry, .form spinbutton, .form textview text, .form combobox button, .form .action {
  background: #2a2d31; color: #e9eaec; border-color: #44484e; box-shadow: none; text-shadow: none; }
.form spinbutton button { background: #2a2d31; color: #e9eaec; border-color: #44484e; }
switch { background: #3c4046; border: 1px solid #6b7078; }
switch slider { background: #d5d8dc; }
switch:checked { background: #1b87b8; border-color: #1b87b8; }
.suggested-action { background: #1b7aa8; color: #ffffff; border-color: #1b7aa8; box-shadow: none; text-shadow: none; }
.suggested-action:disabled { background: #2a2d31; color: #7d8188; border-color: #3c4046; }
"""

CYAN, PURPLE, ORANGE, GREEN, PINK = "#41c7f5", "#a08bf7", "#f6b13d", "#43d17c", "#f576a0"
GRAY = "#8a8f97"


def rgb(color):
    return tuple(int(color[i:i + 2], 16) / 255 for i in (1, 3, 5))


def install_theme():
    Gtk.Settings.get_default().set_property("gtk-application-prefer-dark-theme", True)
    provider = Gtk.CssProvider()
    provider.load_from_data(CSS)
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), provider,
                                             Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)


def styled(widget, *names):
    for name in names:
        widget.get_style_context().add_class(name)
    return widget


def text(content="", *classes, **options):
    options.setdefault("xalign", 0)
    return styled(Gtk.Label(label=content, **options), *classes)


def number(value):
    """Binlik ayırıcılı, küçük değerlerde tek ondalıklı sayı."""
    if value and value < 10 and value != int(value):
        return f"{value:.1f}".replace(".", ",")
    return f"{value:,.0f}".replace(",", ".")


def byte_rate(value):
    for unit in ("B/sn", "KB/sn", "MB/sn"):
        if value < 1000 or unit == "MB/sn":
            return number(value), unit
        value /= 1000


def nice_limit(value):
    """Grafiğin üst sınırı: 1, 2, 5 × 10ⁿ"""
    if value <= 1:
        return 1
    base = 10 ** math.floor(math.log10(value))
    return next(step * base for step in (1, 2, 5, 10) if step * base >= value)


class Chart(Gtk.DrawingArea):
    """Alanı dolgulu, yumuşatılmış canlı çizgi grafik."""

    def __init__(self, color, label, formatter, points=60, grid=False):
        super().__init__(hexpand=True, vexpand=True)
        self.color, self.formatter, self.points, self.grid = rgb(color), formatter, points, grid
        self.values = [0] * points
        self.get_accessible().set_name(f"{label} grafiği")
        self.connect("draw", self._draw)

    def update(self, values):
        self.values = list(values)[-self.points:]
        self.get_accessible().set_description(f"Son değer {self.formatter(self.values[-1])}")
        self.queue_draw()

    def _label(self, cr, content, x, y, right=False):
        layout = self.create_pango_layout(content)
        layout.set_font_description(Pango.FontDescription("9"))
        cr.move_to(x - layout.get_pixel_size()[0] if right else x, y)
        PangoCairo.show_layout(cr, layout)

    def _draw(self, _widget, cr):
        width, height = self.get_allocated_width(), self.get_allocated_height()
        limit = nice_limit(max(self.values))
        top, bottom = 24, height - 8
        cr.set_line_width(1)
        cr.set_source_rgb(*rgb("#3a3e44"))
        for part in range(5 if self.grid else 1):
            y = round(top + (bottom - top) * part / 4) + 0.5
            cr.move_to(0, y)
            cr.line_to(width, y)
        cr.stroke()
        cr.set_source_rgb(*rgb("#a0a4ab"))
        self._label(cr, self.formatter(limit), width - 8, 4, right=True)
        if self.grid:
            self._label(cr, f"{self.points // 60} dakika", 8, 4)

        step = width / (len(self.values) - 1)
        points = [(i * step, bottom - (bottom - top) * v / limit) for i, v in enumerate(self.values)]
        cr.move_to(*points[0])
        for (x0, y0), (x1, y1) in zip(points, points[1:]):
            middle = (x0 + x1) / 2
            cr.curve_to(middle, y0, middle, y1, x1, y1)
        line = cr.copy_path()
        cr.line_to(width, height)
        cr.line_to(0, height)
        cr.close_path()
        fill = cairo.LinearGradient(0, top, 0, height)
        fill.add_color_stop_rgba(0, *self.color, 0.28)
        fill.add_color_stop_rgba(1, *self.color, 0.02)
        cr.set_source(fill)
        cr.fill()
        cr.append_path(line)
        stroke = cairo.LinearGradient(0, 0, width, 0)
        stroke.add_color_stop_rgba(0, *self.color, 1 if self.grid else 0.15)
        stroke.add_color_stop_rgba(0.4, *self.color, 1)
        cr.set_source(stroke)
        cr.set_line_width(2)
        cr.stroke()


# (ölçüm, başlık, renk)
METRICS = [("network", "Ağ", GREEN), ("connections", "Bağlantı", CYAN), ("pieces", "Parça", PURPLE),
           ("fakes", "Sahte paket", ORANGE), ("dns", "DNS", PINK)]


def format_metric(name, value):
    return " ".join(byte_rate(value)) if name == "network" else f"{number(value)} /sn"


def metric_detail(name, monitor):
    totals = monitor.state["totals"] if monitor.state else {}
    total = number(totals.get(name, 0))
    if name == "network":
        down, up = (" ".join(byte_rate(monitor.rates[key])) for key in ("download", "upload"))
        return f"İnen {down}\nGiden {up}"
    if name == "connections":
        return f"Toplam {total}\nDokunulmayan {number(totals.get('untouched', 0))}"
    if name == "fakes":
        return f"Toplam {total}\nEngellenen sahte yanıt {number(totals.get('passive', 0))}"
    if name == "dns":
        return f"Yönlendirilen {total}\nQUIC engeli {number(totals.get('quic', 0))}"
    return f"Toplam {total}"


class Card(Gtk.Box):
    def __init__(self, name, title, color, large=False):
        super().__init__(orientation=Gtk.Orientation.VERTICAL if large else Gtk.Orientation.HORIZONTAL)
        self.name = name
        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, margin=14, margin_end=4)
        texts.pack_start(Gtk.Label(label=f'<span foreground="{color}">●</span>  {title}',
                                   use_markup=True, xalign=0), False, False, 0)
        row = Gtk.Box(spacing=5)
        self.value, self.unit = text("0", "value"), text("", "dim", valign=Gtk.Align.END, margin_bottom=5)
        row.pack_start(self.value, False, False, 0)
        row.pack_start(self.unit, False, False, 0)
        texts.pack_start(row, False, False, 0)
        self.detail = text("", "dim")
        self.detail.set_attributes(_scale(0.86))
        texts.pack_start(self.detail, False, False, 0)
        self.chart = Chart(color, title, lambda value: format_metric(name, value),
                           points=300 if large else 60, grid=large)
        self.chart.set_size_request(60, 150 if large else 112)
        self.pack_start(texts, False, False, 0)
        self.pack_start(self.chart, True, True, 0)

    def update(self, monitor):
        value, unit = format_metric(self.name, monitor.rates[self.name]).split(" ", 1)
        self.value.set_text(value)
        self.unit.set_text(unit)
        self.detail.set_text(metric_detail(self.name, monitor))
        self.chart.update(monitor.history[self.name])


def _scale(factor):
    attributes = Pango.AttrList()
    attributes.insert(Pango.attr_scale_new(factor))
    return attributes


def card_strip():
    """Üstteki beş özet kart."""
    strip = styled(Gtk.Box(homogeneous=True, vexpand=False, vexpand_set=True), "panel")
    cards = [Card(*metric) for metric in METRICS]
    for index, card in enumerate(cards):
        strip.pack_start(styled(card, "split") if index else card, True, True, 0)
    return strip, cards


def performance_page():
    """Son beş dakikanın büyük grafikleri."""
    grid = Gtk.Grid(row_spacing=12, column_spacing=12, column_homogeneous=True, margin=2)
    cards = [Card(*metric, large=True) for metric in METRICS]
    for index, card in enumerate(cards):
        grid.attach(styled(card, "panel"), index % 2, index // 2, 2 if index == 4 else 1, 1)
    return grid, cards


# --- Bağlantı tablosu ------------------------------------------------------

GROUPS = [("yanitladi", "Yanıt veren siteler", CYAN), ("sorun", "Sorunlu siteler", PINK),
          ("dokunulmadi", "Dokunulmayan siteler", GRAY)]
STATUS = {"yanitladi": "Yanıt verdi", "bekliyor": "Bekliyor",
          "kesildi": "Kesildi", "yanitsiz": "Yanıt yok"}
ID, ICON, MARKUP, FIRST = 0, 1, 2, 3
NUMERIC = [("connections", "Bağlantı", number), ("pieces", "Parça", number), ("fakes", "Sahte", number),
           ("ms", "Yanıt süresi", lambda ms: f"{number(ms)} ms" if ms else "–"),
           ("age", "Son görülme", lambda s: "şimdi" if s < 3 else f"{s} sn" if s < 60
            else f"{s // 60} dk" if s < 3600 else f"{s // 3600} sa")]


def group_of(site):
    if site["status"] in ("kesildi", "yanitsiz"):
        return "sorun"
    return "yanitladi" if site["touched"] else "dokunulmadi"


def letter_icon(host):
    """Siteye özgü renkli harf. Site simgesi indirilmez, dışarıya istek yapılmaz."""
    name = host[4:] if host.startswith("www.") else host
    letter = next((c for c in name if c.isalnum()), "?").upper()
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, 20, 20)
    cr = cairo.Context(surface)
    for x, y, angle in ((15, 5, -90), (15, 15, 0), (5, 15, 90), (5, 5, 180)):
        cr.arc(x, y, 5, math.radians(angle), math.radians(angle + 90))
    cr.close_path()
    cr.set_source_rgb(*colorsys.hls_to_rgb(zlib.crc32(host.encode()) % 360 / 360, 0.38, 0.5))
    cr.fill()
    layout = PangoCairo.create_layout(cr)
    layout.set_text(letter, -1)
    layout.set_font_description(Pango.FontDescription("Bold 8"))
    width, height = layout.get_pixel_size()
    cr.move_to((20 - width) / 2, (20 - height) / 2)
    cr.set_source_rgb(1, 1, 1)
    PangoCairo.show_layout(cr, layout)
    return Gdk.pixbuf_get_from_surface(surface, 0, 0, 20, 20)


class SiteTable(Gtk.Overlay):
    def __init__(self, on_select):
        super().__init__()
        self.on_select, self.query, self.sites = on_select, "", {}
        self.sort, self.descending = "age", False
        self.icons, self.highest = {}, {}
        self.store = Gtk.TreeStore(str, object, str, *[int] * len(NUMERIC))
        self.groups = {}
        for name, _, _ in GROUPS:
            self.groups[name] = self.store.append(None, ["#" + name, None, "", *[0] * len(NUMERIC)])

        self.view = Gtk.TreeView(model=self.store, enable_search=False, show_expanders=True)
        self.view.get_accessible().set_name("Siteler")
        column = Gtk.TreeViewColumn("")
        column.set_expand(True)
        icon, name = Gtk.CellRendererPixbuf(xpad=4), Gtk.CellRendererText(ellipsize=Pango.EllipsizeMode.END, ypad=8)
        column.pack_start(icon, False)
        column.pack_start(name, True)
        column.set_cell_data_func(icon, self._icon_cell)
        column.set_cell_data_func(name, self._name_cell)
        self.count = self._header(column, "Site", "host", 0)
        self.view.append_column(column)
        self.totals = {}
        for index, (key, title, _) in enumerate(NUMERIC):
            cell = Gtk.CellRendererText(xalign=1, xpad=12)
            column = Gtk.TreeViewColumn("", cell)
            column.set_min_width(104)
            column.set_cell_data_func(cell, self._number_cell, index)
            self.totals[key] = self._header(column, title, key, 1)
            self.view.append_column(column)
        self.view.get_selection().connect("changed", self._selected)
        self.view.expand_all()

        scroll = Gtk.ScrolledWindow()
        scroll.add(self.view)
        self.add(scroll)
        self.empty = text("", "dim", xalign=0.5, justify=Gtk.Justification.CENTER,
                          halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        self.add_overlay(self.empty)
        self.set_overlay_pass_through(self.empty, True)
        self.update(None)

    def _header(self, column, title, key, align):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        total = text("", "total", xalign=align)
        box.pack_start(total, False, False, 0)
        label = text(title, xalign=align)
        box.pack_start(label, False, False, 0)
        box.show_all()
        column.set_widget(box)
        column.set_alignment(align)
        column.set_clickable(True)
        column.connect("clicked", self._sort_by, key)
        column.title_label, column.title_text, column.sort_key = label, title, key
        return total

    def _sort_by(self, _column, key):
        self.descending = not self.descending if key == self.sort else key not in ("host", "age")
        self.sort = key
        self._fill()

    # --- Hücreler ---

    def _is_group(self, row):
        return self.store[row][ID].startswith("#")

    def _tint(self, cell, row):
        if self._is_group(row):
            color = dict((name, color) for name, _, color in GROUPS)[self.store[row][ID][1:]]
            cell.set_property("cell-background-rgba", Gdk.RGBA(*rgb(color), 0.13))
        else:
            cell.set_property("cell-background-set", False)

    def _icon_cell(self, _column, cell, _model, row, _data):
        self._tint(cell, row)
        cell.set_property("pixbuf", self.store[row][ICON])
        cell.set_property("visible", not self._is_group(row))

    def _name_cell(self, _column, cell, _model, row, _data):
        self._tint(cell, row)
        cell.set_property("markup", self.store[row][MARKUP])

    def _number_cell(self, _column, cell, _model, row, index):
        key, _, formatter = NUMERIC[index]
        value, group = self.store[row][FIRST + index], self._is_group(row)
        self._tint(cell, row)
        cell.set_property("text", "" if group and key in ("ms", "age") else formatter(value))
        cell.set_property("foreground", "#8f949c" if group or not value else "#ffffff")
        highest = self.highest.get(key, 0)
        if not group and key != "age" and highest and value >= highest * 0.6:
            # Yüksek değerler, resimdeki gibi sıcak renkle vurgulanır.
            cell.set_property("cell-background-rgba",
                              Gdk.RGBA(*rgb(ORANGE), 0.4 * (value / highest) ** 2))

    # --- Veri ---

    def set_query(self, query):
        self.query = query.strip().lower()
        self._fill()

    def update(self, state):
        # root birden çok kullanıcının aynı sitesini görebilir; en son görülen gösterilir.
        self.sites = {site["host"]: site for site in state["sites"]} if state else {}
        if not state:
            message = "PardusDPI kapalı.\nSağ üstteki anahtarla açın."
        elif not self.sites:
            message = "Henüz bağlantı yok.\nBir site açtığınızda burada görünür."
        else:
            message = ""
        self.empty.set_text(message)
        self._fill()

    def _fill(self):
        shown = [site for host, site in self.sites.items() if self.query in host.lower()]
        self.highest = {key: max((site[key] for site in shown), default=0) for key, _, _ in NUMERIC}
        self.count.set_text(f"{len(shown)} site")
        for key, _, formatter in NUMERIC[:3]:
            self.totals[key].set_text(formatter(sum(site[key] for site in shown)))
        answered = [site["ms"] for site in shown if site["ms"]]
        self.totals["ms"].set_text(f"ort. {number(sum(answered) / len(answered))} ms" if answered else "")
        for column in self.view.get_columns():
            arrow = (" ⌄" if self.descending else " ⌃") if column.sort_key == self.sort else ""
            column.title_label.set_text(column.title_text + arrow)

        for name, title, color in GROUPS:
            members = sorted((site for site in shown if group_of(site) == name), key=lambda s: s["host"])
            members.sort(key=lambda s: s[self.sort], reverse=self.descending)
            self._fill_group(self.groups[name], title, color, members)

    def _fill_group(self, parent, title, color, members):
        sums = [sum(site[key] for site in members) for key, _, _ in NUMERIC[:3]]
        self.store.set(parent, {MARKUP: f'<span foreground="{color}">■</span>  <b>{title}</b>   '
                                        f'<span foreground="{color}">{len(members)}</span>',
                                **{FIRST + i: value for i, value in enumerate(sums)}})
        was_empty = not self.store.iter_has_child(parent)
        rows = {}
        row = self.store.iter_children(parent)
        wanted = {site["host"] for site in members}
        while row:
            host = self.store[row][ID]
            if host in wanted:
                rows[host] = row.copy()
                row = self.store.iter_next(row)
            elif not self.store.remove(row):
                row = None
        for site in members:
            host = site["host"]
            if host not in rows:
                if host not in self.icons:
                    self.icons[host] = letter_icon(host)
                rows[host] = self.store.append(parent, [host, self.icons[host], "", *[0] * len(NUMERIC)])
            note = "" if site["status"] == "yanitladi" else f"  ·  {STATUS[site['status']]}"
            self.store.set(rows[host], {
                MARKUP: f'{GLib.markup_escape_text(host)}   '
                        f'<span foreground="#8f949c">{site["protocol"]}{note}</span>',
                **{FIRST + i: site[key] for i, (key, _, _) in enumerate(NUMERIC)}})
        for index, site in enumerate(members):
            current = self.store.iter_nth_child(parent, index)
            if self.store[current][ID] != site["host"]:
                self.store.swap(current, rows[site["host"]])
        if was_empty and members:
            self.view.expand_row(self.store.get_path(parent), False)

    def _selected(self, selection):
        _, row = selection.get_selected()
        self.on_select(self.store[row][ID] if row and not self._is_group(row) else None)


# --- Yan panel -------------------------------------------------------------

class Item(Gtk.Box):
    """Renkli simge, küçük başlık, kalın değer ve açıklama."""

    def __init__(self, title, icon, color):
        super().__init__(spacing=14)
        image = styled(Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.LARGE_TOOLBAR), "item-icon")
        provider = Gtk.CssProvider()
        red, green, blue = (round(part * 255) for part in rgb(color))
        provider.load_from_data(
            f".item-icon {{ background: rgba({red},{green},{blue},0.2); color: {color}; }}".encode())
        image.get_style_context().add_provider(provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)
        image.set_valign(Gtk.Align.START)
        self.pack_start(image, False, False, 0)
        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        texts.pack_start(text(title, "dim"), False, False, 0)
        self.value = text("", wrap=True, selectable=False)
        self.value.set_attributes(_bold())
        self.detail = text("", "dim", wrap=True)
        texts.pack_start(self.value, False, False, 0)
        texts.pack_start(self.detail, False, False, 0)
        self.pack_start(texts, True, True, 0)

    def set(self, value, detail=""):
        self.value.set_text(value)
        self.detail.set_text(detail)


def _bold():
    attributes = Pango.AttrList()
    attributes.insert(Pango.attr_weight_new(Pango.Weight.SEMIBOLD))
    return attributes
