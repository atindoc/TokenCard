"""Segmented equalizer and vertical charts shared by both views."""

import math
import re

import cairo
from gi import require_foreign
from gi.repository import GLib, Gtk

require_foreign("cairo")

PALETTE = (
    (1.0, 0.412, 0.706),       # pop pink
    (0.0, 0.749, 1.0),         # pop blue
    (1.0, 0.867, 0.0),         # pop yellow
    (0.643, 0.525, 1.0),       # pop violet
)

STREET = {
    "green": (0.0, 0.749, 1.0), "cyan": (0.0, 0.749, 1.0),
    "blue": (0.0, 0.749, 1.0), "purple": (0.643, 0.525, 1.0),
    "yellow": (1.0, 0.867, 0.0), "orange": (1.0, 0.412, 0.706),
    "red": (1.0, 0.412, 0.706), "pink": (1.0, 0.412, 0.706),
}

INK = (0.102, 0.110, 0.173)

# Reasons are painted in a stable order so a color always means the same cause.
MISS_COLORS = (
    (1.0, 0.412, 0.706), (0.0, 0.749, 1.0), (1.0, 0.867, 0.0),
    (0.643, 0.525, 1.0), (0.16, 0.66, 0.51), (0.91, 0.47, 0.09),
    (0.85, 0.23, 0.57), (0.0, 0.56, 0.66),
)

MONEY_MARKERS = ("$", "¥", "€", "£", "USD", "CNY", "RMB", "JPY", "EUR", "GBP")

DAY_COLORS = (
    (0.0, 0.52, 0.62),   # cyan
    (0.10, 0.30, 0.82),  # blue
    (0.38, 0.12, 0.65),  # purple
    (0.92, 0.70, 0.0),   # yellow: at the daily ceiling
    (0.85, 0.36, 0.0),   # orange: above the ceiling
    (0.04, 0.34, 0.16),  # dark green: far above
    (0.68, 0.06, 0.08),  # red: extreme
)


def token_day_color(value):
    """Daily Token tiers: <10M cyan, 10-50M blue, 50-100M orange, 100-500M purple, 500M+ red."""
    if value >= 500_000_000:
        return DAY_COLORS[6]
    if value >= 100_000_000:
        return DAY_COLORS[2]
    if value >= 50_000_000:
        return DAY_COLORS[4]
    if value >= 10_000_000:
        return DAY_COLORS[1]
    return DAY_COLORS[0]


TOKEN_LOW_BREAK = 50_000_000


def token_axis_value(step, cap):
    """Seven-cell Token scale: 0-50M fills the bottom four cells, 50M-cap the top three."""
    if cap <= TOKEN_LOW_BREAK:
        return cap * step / 7
    if step <= 4:
        return TOKEN_LOW_BREAK * step / 4
    return TOKEN_LOW_BREAK + (cap - TOKEN_LOW_BREAK) * (step - 4) / 3


def token_bar_ratio(value, cap):
    if cap <= TOKEN_LOW_BREAK:
        return min(1, value / cap) if cap else 0
    if value <= TOKEN_LOW_BREAK:
        return value / TOKEN_LOW_BREAK * 4 / 7
    return min(1, (4 + (value - TOKEN_LOW_BREAK) / (cap - TOKEN_LOW_BREAK) * 3) / 7)


COST_LOW_BREAK = 15.0
COST_TOP = 100.0


def cost_axis_value(step, cap=COST_TOP):
    if cap <= COST_LOW_BREAK:
        return cap * step / 7
    if step <= 4:
        return COST_LOW_BREAK * step / 4
    return COST_LOW_BREAK + (cap - COST_LOW_BREAK) * (step - 4) / 3


def cost_bar_ratio(value, cap=COST_TOP):
    if cap <= COST_LOW_BREAK:
        return min(1, value / cap) if cap else 0
    if value <= COST_LOW_BREAK:
        return value / COST_LOW_BREAK * 4 / 7
    return min(1, (4 + (value - COST_LOW_BREAK) / (cap - COST_LOW_BREAK) * 3) / 7)


def cost_color(value):
    """Cost tiers: <8 cyan, 8-15 blue, 15-30 orange, 30-100 purple, 100+ red."""
    if value >= 100:
        return DAY_COLORS[6]
    if value >= 30:
        return DAY_COLORS[2]
    if value >= 15:
        return DAY_COLORS[4]
    if value >= 8:
        return DAY_COLORS[1]
    return DAY_COLORS[0]


def short_number(value):
    """Compact axis text: 950, 12.5K, 3.4M, 1000M."""
    value = float(value or 0)
    for unit, size in (("M", 1_000_000), ("K", 1_000)):
        if abs(value) >= size:
            scaled = value / size
            text = f"{scaled:.1f}".rstrip("0").rstrip(".")
            return f"{text}{unit}"
    return f"{value:.0f}"


def axis_unit(value):
    """Return the display scale and unit for a chart ceiling; never use B."""
    if abs(value) >= 1_000_000:
        return 1_000_000, "M"
    if abs(value) >= 1_000:
        return 1_000, "K"
    return 1, ""


def scaled_tick(value, scale):
    scaled = value / scale if scale else value
    text = f"{scaled:.1f}".rstrip("0").rstrip(".")
    return text


def compact_label(value, scale, unit):
    """Top-of-bar label: 50,xxx,xxx becomes 50M (only the whole part)."""
    if not scale:
        return f"{int(max(0, value))}"
    return f"{int(max(0, value) / scale)}{unit}"


def looks_like_money(text):
    """True when a formatted value ends with a currency symbol or code."""
    return bool(re.search(r"(?:\s|^)(?:USD|CNY|RMB|JPY|EUR|GBP|[$¥€£])\s*$", str(text).strip()))


def token_tier(value):
    """Logarithmic street-color tier, from comfortable green to extreme red."""
    value = max(0, value or 0)
    for ceiling, name in (
        (1_000_000, "green"), (10_000_000, "cyan"), (100_000_000, "blue"),
        (1_000_000_000, "purple"), (10_000_000_000, "yellow"),
        (100_000_000_000, "orange"), (float("inf"), "red"),
    ):
        if value < ceiling:
            return name


def horizontal_band(title, value, ratio, color="green", subtitle="", action=None, show_value=True, show_bar=True):
    """Two-line metric: small title above a row with the exact value and color strip."""
    row = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
    row.add_css_class("compact-band")
    row.add_css_class(f"band-{color}")
    title_label = Gtk.Label(label=title, xalign=0, ellipsize=3)
    title_label.add_css_class("compact-band-title")
    row.append(title_label)
    line = Gtk.Box(spacing=10, valign=Gtk.Align.CENTER)
    if show_value:
        numeric = str(value).replace(",", "")
        if numeric.isdigit():
            exact = colored_token_number(int(numeric))
            exact.set_halign(Gtk.Align.START)
            exact.add_css_class("compact-band-value")
        elif looks_like_money(value):
            exact = colored_money_number(str(value))
            exact.set_halign(Gtk.Align.START)
        else:
            exact = Gtk.Label(label=str(value), xalign=0, ellipsize=3, valign=Gtk.Align.CENTER)
            exact.add_css_class("compact-band-value")
        line.append(exact)
    if show_bar:
        area = Gtk.DrawingArea(
            content_width=136, content_height=22,
            hexpand=True, halign=Gtk.Align.FILL, valign=Gtk.Align.CENTER,
        )
        rgb = {
            "green": (.08, .45, .26), "cyan": (0.0, .52, .62),
            "blue": (.10, .30, .82), "purple": (.38, .12, .65),
            "red": (.68, .06, .08), "pink": (.70, .10, .35),
        }.get(color, (.10, .30, .82))

        def draw(_area, ctx, width, height):
            x, y, w, h = 1, 1, max(1, width - 2), height - 2
            ctx.rectangle(x, y, w, h)
            ctx.set_source_rgb(1.0, .82, 0.0)
            ctx.fill()
            fill = w * min(1, max(0, ratio or 0))
            if fill:
                ctx.rectangle(x, y, fill, h)
                ctx.set_source_rgb(*rgb)
                ctx.fill()
            ctx.rectangle(x, y, w, h)
            ctx.set_source_rgb(0, 0, 0)
            ctx.set_line_width(2)
            ctx.stroke()

        area.set_draw_func(draw)
        line.append(area)
    row.append(line)
    if action:
        click = Gtk.GestureClick(button=1)
        click.connect("released", lambda *_: action())
        row.add_controller(click)
        row.set_cursor_from_name("pointer")
    return row


def colored_token_number(value, max_groups=None):
    """Render three-digit groups with a six-color rank palette."""
    box = Gtk.Box(spacing=1, halign=Gtk.Align.END, valign=Gtk.Align.CENTER)
    box.add_css_class("token-number")
    groups = []
    digits = str(max(0, int(value)))
    while digits:
        groups.insert(0, digits[-3:])
        digits = digits[:-3]
    original_count = len(groups)
    omitted = max_groups is not None and original_count > max_groups
    if omitted:
        groups = groups[:max_groups]
    for index, group in enumerate(groups):
        distance = original_count - index - 1
        css = f"token-rank-{distance % 6}"
        if index:
            comma = Gtk.Label(label=",")
            comma.add_css_class(css)
            comma.set_valign(Gtk.Align.CENTER)
            box.append(comma)
        part = Gtk.Label(label=group)
        part.add_css_class(css)
        part.set_valign(Gtk.Align.CENTER)
        box.append(part)
    if omitted:
        tail = Gtk.Label(label="..")
        tail.add_css_class("token-rank-0")
        tail.set_valign(Gtk.Align.CENTER)
        box.append(tail)
    return box


def colored_money_number(text):
    """Render exported money with the same three-digit color rhythm as tokens."""
    outer = Gtk.Box(spacing=5, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
    outer.add_css_class("token-number")
    for item_index, item in enumerate(str(text).split(" · ")):
        match = re.fullmatch(
            r"([−-]?)([\d,]+)(\.\d+)?((?:E[+-]?\d+)?)\s*(.+)?", item.strip(), re.IGNORECASE,
        )
        if not match:
            fallback = Gtk.Label(label=item)
            fallback.add_css_class("token-rank-0")
            fallback.set_valign(Gtk.Align.CENTER)
            outer.append(fallback)
            continue
        sign, integer, fraction, exponent, symbol = match.groups()
        digits = integer.replace(",", "")
        triples = []
        while digits:
            triples.insert(0, digits[-3:])
            digits = digits[:-3]
        if item_index:
            separator = Gtk.Label(label=" · ")
            separator.add_css_class("money-unit")
            separator.set_valign(Gtk.Align.CENTER)
            outer.append(separator)
        for index, group in enumerate(triples):
            distance = len(triples) - index - 1
            css = f"token-rank-{distance % 6}"
            if index == 0 and int(integer.replace(",", "") or 0) >= 1000:
                css = "money-high"
            prefix = sign if index == 0 else ","
            part = Gtk.Label(label=prefix + group)
            part.add_css_class(css)
            part.add_css_class("money-integer")
            part.set_valign(Gtk.Align.CENTER)
            outer.append(part)
        fraction_text = f"{fraction or ''}{exponent or ''}"
        if fraction_text:
            fraction_label = Gtk.Label(label=fraction_text)
            fraction_label.add_css_class("money-fraction")
            fraction_label.set_valign(Gtk.Align.CENTER)
            outer.append(fraction_label)
        if symbol:
            unit = Gtk.Label(label=f" {symbol}")
            unit.add_css_class("money-unit")
            unit.set_valign(Gtk.Align.CENTER)
            outer.append(unit)
    return outer


def _draw_grouped_token(ctx, value, x, baseline, size, align="center", palette=None):
    """Draw exact Token digits with the same rank palette as GTK labels."""
    groups = f"{max(0, int(value)):,}".split(",")
    parts = []
    palette = palette or (
        (0, .56, .66), (.88, .76, 0), (.14, .42, .99),
        (.49, .21, .85), (.72, .11, .11), (.50, 0, 0),
    )
    for index, group in enumerate(groups):
        distance = len(groups) - index - 1
        color = palette[distance % len(palette)]
        text = ("," if index else "") + group
        parts.append((text, color))
    ctx.set_font_size(size)
    widths = [ctx.text_extents(text).x_advance for text, _color in parts]
    total = sum(widths)
    cursor = x - total / 2 if align == "center" else x - total
    for (text, color), width in zip(parts, widths):
        ctx.set_source_rgb(*color)
        ctx.move_to(cursor, baseline)
        ctx.show_text(text)
        cursor += width


def usage_table_row(name, value, maximum, color="blue", action=None):
    """DeepSeek-like light table row: label, one wide bar, grouped exact value."""
    row = Gtk.Box(spacing=16, valign=Gtk.Align.CENTER)
    row.add_css_class("usage-row")
    title = Gtk.Label(label=name, xalign=0)
    title.add_css_class("usage-name")
    title.set_size_request(110, -1)
    row.append(title)
    bar = Gtk.DrawingArea(content_height=38, hexpand=True)
    rgb = STREET.get(color, (0.0, 0.75, 1.0))

    def draw(_area, ctx, width, height):
        x, y, w, h = 0, (height - 18) / 2, width, 18
        ctx.rectangle(x, y, w, h)
        ctx.set_source_rgb(1.0, 0.87, 0.0)
        ctx.fill()
        ctx.rectangle(x, y, w, h)
        ctx.set_source_rgb(0, 0, 0)
        ctx.set_line_width(3)
        ctx.stroke()
        fill = w * min(1, max(0, value / maximum if maximum else 0))
        if fill:
            ctx.rectangle(x, y, fill, h)
            ctx.set_source_rgb(*rgb)
            ctx.fill()

    bar.set_draw_func(draw)
    row.append(bar)
    exact = colored_token_number(value)
    exact.add_css_class("token-number")
    exact.set_size_request(150, -1)
    row.append(exact)
    if action:
        click = Gtk.GestureClick(button=1)
        click.connect("released", lambda *_: action())
        row.add_controller(click)
        row.set_cursor_from_name("pointer")
    return row


def _scrollable_chart(area):
    """Wrap a wide chart and reveal its newest column once GTK has measured it."""
    viewport = Gtk.ScrolledWindow(
        hscrollbar_policy=Gtk.PolicyType.AUTOMATIC,
        vscrollbar_policy=Gtk.PolicyType.NEVER,
        propagate_natural_height=True,
    )
    viewport.add_css_class("daily-scroll")
    viewport.set_overlay_scrolling(True)
    viewport.set_direction(Gtk.TextDirection.LTR)
    viewport.set_child(area)
    viewport.set_opacity(0)

    state = {"last_geometry": None, "stable_frames": 0, "attempts": 0, "source": 0}

    def reveal_latest_when_stable():
        adjustment = viewport.get_hadjustment()
        geometry = (adjustment.get_lower(), adjustment.get_upper(), adjustment.get_page_size())
        state["attempts"] += 1
        if geometry == state["last_geometry"] and geometry[1] > 0 and geometry[2] > 0:
            state["stable_frames"] += 1
        else:
            state["last_geometry"] = geometry
            state["stable_frames"] = 0

        # Wait for two identical allocations. Moving at idle and again 60 ms
        # later made the thumb visibly bounce as its page size was still changing.
        if state["stable_frames"] < 2 and state["attempts"] < 12:
            return GLib.SOURCE_CONTINUE
        maximum = max(adjustment.get_lower(), adjustment.get_upper() - adjustment.get_page_size())
        adjustment.set_value(maximum)
        viewport.set_opacity(1)
        state["source"] = 0
        return GLib.SOURCE_REMOVE

    def mapped(_viewport):
        if state["source"]:
            GLib.source_remove(state["source"])
        state.update(last_geometry=None, stable_frames=0, attempts=0)
        state["source"] = GLib.timeout_add(16, reveal_latest_when_stable)

    viewport.connect("map", mapped)
    return viewport


def daily_bar_chart(rows, on_select=None, selected=None, ceiling=None):
    """Scrollable daily Token chart with a fixed, non-maximum visual ceiling."""
    rows = list(rows)
    plot_width = max(900, 132 + len(rows) * 112)
    plot_height = 288
    area = Gtk.DrawingArea(content_width=plot_width, content_height=plot_height)
    values = sorted((max(0, value or 0) for _, value in rows), reverse=True)
    values = [value for value in values if value]
    if ceiling and ceiling > 0:
        cap = int(ceiling)
    else:
        # Default top is 500M; 40M sits four cells up on the six-cell scale.
        cap = 500_000_000
    cap = max(1, cap)
    scale, unit = axis_unit(values[0] if values else cap)
    state = {"selected": selected}

    def draw(_area, ctx, width, height):
        ctx.set_antialias(cairo.ANTIALIAS_NONE)
        ctx.set_source_rgb(1, 1, 1)
        ctx.paint()
        left, top, bottom = 120, 34, height - 58
        chart_height = bottom - top
        ctx.select_font_face("Monospace", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        if unit:
            ctx.set_font_size(10)
            ctx.set_source_rgb(.1, .1, .1)
            ctx.move_to(8, top - 8)
            ctx.show_text(unit)
        for step in range(8):
            y = bottom - chart_height * step / 7
            ctx.set_source_rgb(.82, .82, .82)
            ctx.set_line_width(1)
            ctx.move_to(left, y)
            ctx.line_to(width - 12, y)
            ctx.stroke()
            label = scaled_tick(token_axis_value(step, cap), scale)
            ext = ctx.text_extents(label)
            ctx.set_source_rgb(.1, .1, .1)
            ctx.move_to(left - 10 - ext.width, y + 4)
            ctx.show_text(label)
        for index, (day, value) in enumerate(rows):
            value = max(0, value or 0)
            x = left + 18 + index * 100
            ratio = token_bar_ratio(value, cap)
            bar_height = chart_height * ratio
            y = bottom - bar_height
            color = token_day_color(value)
            if value:
                ctx.set_source_rgb(*color)
                ctx.rectangle(x, y, 52, max(2, bar_height))
                ctx.fill()
                ctx.set_source_rgb(.17, .17, .17)
                ctx.set_line_width(5 if day == state["selected"] else 2)
                ctx.rectangle(x, y, 52, max(2, bar_height))
                ctx.stroke()
            else:
                ctx.set_source_rgb(.78, .78, .78)
                ctx.rectangle(x, bottom - 2, 52, 2)
                ctx.fill()
            label = compact_label(value, scale, unit)
            ctx.set_font_size(15)
            ctx.set_source_rgb(.1, .1, .1)
            ext = ctx.text_extents(label)
            ctx.move_to(x + 26 - ext.width / 2, max(15, y - 7))
            ctx.show_text(label)
            date_text = day[5:] if len(day) >= 10 else day
            ext = ctx.text_extents(date_text)
            ctx.set_source_rgb(.1, .1, .1)
            ctx.move_to(x + 26 - ext.width / 2, height - 30)
            ctx.show_text(date_text)
        ctx.set_source_rgb(0, 0, 0)
        ctx.set_line_width(3)
        ctx.move_to(left, top)
        ctx.line_to(left, bottom)
        ctx.stroke()
        ctx.move_to(left, bottom)
        ctx.line_to(width - 12, bottom)
        ctx.stroke()

    area.set_draw_func(draw)
    if on_select:
        click = Gtk.GestureClick(button=1)
        def select_day(_gesture, _count, x, _y):
            index = int((x - 120 - 18) // 100)
            if 0 <= index < len(rows):
                on_select(rows[index][0])
        click.connect("released", select_day)
        area.add_controller(click)
        area.set_cursor_from_name("pointer")
    viewport = _scrollable_chart(area)

    def set_selected_day(day):
        state["selected"] = day
        area.queue_draw()
    viewport.set_selected_day = set_selected_day
    viewport.chart_ceiling = cap
    return viewport


def daily_cost_chart(rows, ceiling=15.0, unit="¥", on_select=None, selected=None):
    """Daily Platform cost chart with the same color tiers as daily tokens."""
    rows = [(day, max(0.0, float(value or 0))) for day, value in rows]
    plot_width = max(840, 132 + len(rows) * 112)
    plot_height = 280
    area = Gtk.DrawingArea(content_width=plot_width, content_height=plot_height)
    cap = float(ceiling or 15.0)
    state = {"selected": selected}

    def draw(_area, ctx, width, height):
        ctx.set_antialias(cairo.ANTIALIAS_NONE)
        ctx.set_source_rgb(1, 1, 1)
        ctx.paint()
        left, top, bottom = 96, 34, height - 54
        chart_height = bottom - top
        ctx.select_font_face("Monospace", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        ctx.set_font_size(10)
        ctx.set_source_rgb(.1, .1, .1)
        ctx.move_to(12, top - 8)
        ctx.show_text(unit)
        for step in range(8):
            y = bottom - chart_height * step / 7
            ctx.set_source_rgb(.82, .82, .82)
            ctx.set_line_width(1)
            ctx.move_to(left, y)
            ctx.line_to(width - 12, y)
            ctx.stroke()
            label = f"{cost_axis_value(step, cap):.1f}".rstrip("0").rstrip(".")
            ext = ctx.text_extents(label)
            ctx.set_source_rgb(.1, .1, .1)
            ctx.move_to(left - 10 - ext.width, y + 4)
            ctx.show_text(label)
        for index, (day, value) in enumerate(rows):
            x = left + 18 + index * 100
            ratio = cost_bar_ratio(value, cap)
            bar_height = chart_height * ratio
            y = bottom - bar_height
            color = cost_color(value)
            if value:
                ctx.set_source_rgb(*color)
                ctx.rectangle(x, y, 52, max(2, bar_height))
                ctx.fill()
                ctx.set_source_rgb(.17, .17, .17)
                ctx.set_line_width(5 if day == state["selected"] else 2)
                ctx.rectangle(x, y, 52, max(2, bar_height))
                ctx.stroke()
            else:
                ctx.set_source_rgb(.78, .78, .78)
                ctx.rectangle(x, bottom - 2, 52, 2)
                ctx.fill()
            label = f"{value:.1f}".rstrip("0").rstrip(".")
            ctx.set_font_size(14)
            ctx.set_source_rgb(.1, .1, .1)
            ext = ctx.text_extents(label)
            ctx.move_to(x + 26 - ext.width / 2, max(15, y - 7))
            ctx.show_text(label)
            date_text = day[5:] if len(day) >= 10 else day
            ext = ctx.text_extents(date_text)
            ctx.move_to(x + 26 - ext.width / 2, height - 28)
            ctx.show_text(date_text)
        ctx.set_source_rgb(0, 0, 0)
        ctx.set_line_width(3)
        ctx.move_to(left, top)
        ctx.line_to(left, bottom)
        ctx.stroke()
        ctx.move_to(left, bottom)
        ctx.line_to(width - 12, bottom)
        ctx.stroke()

    area.set_draw_func(draw)
    if on_select:
        click = Gtk.GestureClick(button=1)
        def select_day(_gesture, _count, x, _y):
            index = int((x - 96 - 18) // 100)
            if 0 <= index < len(rows):
                on_select(rows[index][0])
        click.connect("released", select_day)
        area.add_controller(click)
        area.set_cursor_from_name("pointer")
    viewport = _scrollable_chart(area)

    def set_selected_day(day):
        state["selected"] = day
        area.queue_draw()
    viewport.set_selected_day = set_selected_day
    viewport.chart_ceiling = cap
    return viewport


def daily_miss_chart(rows, reasons, on_select=None, selected=None):
    """Stacked daily cache-miss chart; each reason keeps a stable color."""
    rows = [(day, {reason: max(0, value or 0) for reason, value in values.items()})
            for day, values in rows]
    reasons = [reason for reason in reasons if any(reason in values for _, values in rows)]
    plot_width = max(900, 132 + len(rows) * 112)
    plot_height = 300
    area = Gtk.DrawingArea(content_width=plot_width, content_height=plot_height)
    totals = {day: sum(values.values()) for day, values in rows}
    peak = max(totals.values(), default=0) or 1
    state = {"selected": selected}

    def draw(_area, ctx, width, height):
        ctx.set_antialias(cairo.ANTIALIAS_NONE)
        ctx.set_source_rgb(1, 1, 1)
        ctx.paint()
        left, top, bottom = 120, 34, height - 58
        chart_height = bottom - top
        ctx.select_font_face("Monospace", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        for step in range(8):
            y = bottom - chart_height * step / 7
            ctx.set_source_rgb(.82, .82, .82)
            ctx.set_line_width(1)
            ctx.move_to(left, y)
            ctx.line_to(width - 12, y)
            ctx.stroke()
            label = short_number(peak * step / 7)
            ext = ctx.text_extents(label)
            ctx.set_source_rgb(.1, .1, .1)
            ctx.move_to(left - 10 - ext.width, y + 4)
            ctx.show_text(label)
        for index, (day, values) in enumerate(rows):
            x = left + 18 + index * 100
            y = bottom
            for reason_index, reason in enumerate(reasons):
                value = values.get(reason, 0)
                if not value:
                    continue
                segment = chart_height * value / peak
                y -= segment
                ctx.set_source_rgb(*MISS_COLORS[reason_index % len(MISS_COLORS)])
                ctx.rectangle(x, y, 52, max(2, segment))
                ctx.fill_preserve()
                ctx.set_source_rgb(.1, .1, .1)
                ctx.set_line_width(3)
                ctx.stroke()
            total = totals[day]
            if total:
                ctx.set_source_rgb(.1, .1, .1)
                _draw_grouped_token(ctx, total, x + 26, max(15, y - 7), 17)
            date_text = day[5:] if len(day) >= 10 else day
            ext = ctx.text_extents(date_text)
            ctx.move_to(x + 26 - ext.width / 2, height - 30)
            ctx.show_text(date_text)
            if day == state["selected"]:
                ctx.set_source_rgb(.1, .1, .1)
                ctx.set_line_width(2)
                ctx.rectangle(x - 3, top, 58, bottom - top)
                ctx.stroke()
        ctx.set_source_rgb(0, 0, 0)
        ctx.set_line_width(3)
        ctx.move_to(left, top)
        ctx.line_to(left, bottom)
        ctx.stroke()
        ctx.move_to(left, bottom)
        ctx.line_to(width - 12, bottom)
        ctx.stroke()

    area.set_draw_func(draw)
    if on_select:
        click = Gtk.GestureClick(button=1)
        def select_day(_gesture, _count, x, _y):
            index = int((x - 120 - 18) // 100)
            if 0 <= index < len(rows):
                on_select(rows[index][0])
        click.connect("released", select_day)
        area.add_controller(click)
        area.set_cursor_from_name("pointer")
    viewport = _scrollable_chart(area)

    def set_selected_day(day):
        state["selected"] = day
        area.queue_draw()
    viewport.set_selected_day = set_selected_day
    return viewport


def _dots(ctx, x, y, width, height):
    """Small crisp print dots for the desktop widget's color bands."""
    ctx.save()
    ctx.rectangle(x, y, width, height)
    ctx.clip()
    ctx.set_source_rgba(0, 0, 0, .28)
    for row, dot_y in enumerate(range(int(y) + 4, int(y + height), 7)):
        offset = 3 if row % 2 else 0
        for dot_x in range(int(x) + 4 + offset, int(x + width), 7):
            ctx.arc(dot_x, dot_y, 1.2, 0, math.tau)
            ctx.fill()
    ctx.restore()


def model_pie_chart(models, size=300):
    """Pixel-edged model allocation pie chart."""
    rows = [(name, max(0, value or 0)) for name, value in models if value is not None]
    total = sum(value for _, value in rows)
    area = Gtk.DrawingArea(content_width=size, content_height=size)

    def draw(_area, ctx, width, height):
        ctx.set_antialias(cairo.ANTIALIAS_NONE)
        ctx.set_source_rgb(1, 1, 1)
        ctx.paint()
        cx, cy, radius = width / 2, height / 2, min(width, height) / 2 - 20
        if not total:
            ctx.set_source_rgb(1, 1, 1)
            ctx.arc(cx, cy, radius, 0, math.tau)
            ctx.fill_preserve()
            ctx.set_source_rgb(1, 1, 1)
            ctx.set_line_width(4)
            ctx.stroke()
            return
        angle = -math.pi / 2
        for index, (_name, value) in enumerate(rows):
            sweep = math.tau * value / total
            ctx.move_to(cx, cy)
            ctx.arc(cx, cy, radius, angle, angle + sweep)
            ctx.close_path()
            ctx.set_source_rgb(*PALETTE[index % len(PALETTE)])
            ctx.fill_preserve()
            ctx.set_source_rgb(.1, .1, .1)
            ctx.set_line_width(4)
            ctx.stroke()
            angle += sweep
        ctx.set_source_rgb(1, 1, 1)
        ctx.arc(cx, cy, radius * .42, 0, math.tau)
        ctx.fill_preserve()
        ctx.set_source_rgb(.1, .1, .1)
        ctx.set_line_width(4)
        ctx.stroke()
        ctx.select_font_face("Monospace", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        ctx.set_font_size(18)
        _draw_grouped_token(ctx, total, cx, cy + 4, 18)

    area.set_draw_func(draw)
    return area


def cylinder_gauge(title, remaining, detail=""):
    """Flat pop-art quota cylinder with a black comic outline."""
    area = Gtk.DrawingArea(content_width=170, content_height=168, hexpand=True)

    def draw(_area, ctx, width, height):
        cx, top, bottom = width / 2, 38, height - 27
        w, cap = min(92, width - 34), 16
        left = cx - w / 2
        ctx.set_line_width(4)
        ctx.set_source_rgb(0, 0, 0)
        ctx.arc(cx, top, w / 2, math.pi, 2 * math.pi)
        ctx.line_to(left + w, bottom)
        ctx.arc(cx, bottom, w / 2, 0, math.pi)
        ctx.close_path()
        ctx.stroke_preserve()
        ctx.set_source_rgb(1.0, 0.87, 0.0)
        ctx.fill()
        fill_top = bottom - (bottom - top) * min(1, max(0, remaining))
        ctx.save()
        ctx.rectangle(left + 2, fill_top, w - 4, bottom - fill_top)
        ctx.clip()
        fill_color = (0.0, 0.75, 1.0) if remaining >= .55 else (1.0, 0.41, .71)
        ctx.set_source_rgb(*fill_color)
        ctx.paint()
        ctx.restore()
        ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        ctx.set_font_size(11)
        ctx.set_source_rgb(0, 0, 0)
        ext = ctx.text_extents(title)
        ctx.move_to(cx - ext.width / 2, 16)
        ctx.show_text(title)
        text = f"{round(remaining * 100)}%"
        ctx.set_font_size(18)
        ext = ctx.text_extents(text)
        ctx.set_source_rgb(0, 0, 0)
        ctx.move_to(cx - ext.width / 2, bottom - 10)
        ctx.show_text(text)
        if detail:
            ctx.set_font_size(10)
            ctx.set_source_rgb(0, 0, 0)
            ext = ctx.text_extents(detail)
            ctx.move_to(cx - ext.width / 2, height - 5)
            ctx.show_text(detail)

    area.set_draw_func(draw)
    return area


def _pill(ctx, x, y, w, h, radius):
    if h <= 0 or w <= 0:
        return
    r = min(radius, w / 2, h / 2)
    ctx.new_sub_path()
    ctx.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    ctx.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    ctx.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    ctx.arc(x + r, y + r, r, math.pi, math.pi * 1.5)
    ctx.close_path()


def equalizer(columns, *, compact=False):
    """Columns are (label, normalized level or None, tooltip, palette index)."""
    chart = Gtk.DrawingArea(content_height=104 if compact else 152, hexpand=True)

    def draw(_area, ctx, width, height):
        if not columns:
            return
        slot = width / len(columns)
        bar = min(30 if compact else 46, slot * (0.50 if compact else 0.70))
        top, base = 6, height - 7
        segments = 12 if compact else 16
        space = (base - top) / segments
        gap = min(3, space * 0.40)
        if not compact:
            ctx.set_line_width(1)
            for j in range(5):
                y = base - j * (base - top) / 4
                ctx.move_to(0, y + 0.5)
                ctx.line_to(width, y + 0.5)
            ctx.set_source_rgba(0.5, 0.5, 0.65, 0.20)
            ctx.stroke()
        for i, (_, value, _, palette) in enumerate(columns):
            fill_color = PALETTE[palette % len(PALETTE)]
            x = slot * (i + 0.5) - bar / 2
            for j in range(segments):
                y = base - (j + 1) * space
                ctx.rectangle(x, y, bar, space - gap)
                ctx.set_source_rgb(1.0, 0.87, 0.0)
                ctx.fill()
                ctx.rectangle(x, y, bar, space - gap)
                ctx.set_source_rgb(0, 0, 0)
                ctx.set_line_width(1.5)
                ctx.stroke()
                fill = 0 if value is None else min(1, max(0, value * segments - j))
                if fill:
                    filled = (space - gap) * fill
                    ctx.rectangle(x, y + space - gap - filled, bar, filled)
                    ctx.set_source_rgb(*fill_color)
                    ctx.fill()
            if value is None:
                ctx.rectangle(x + bar * 0.25, base + 2, bar * 0.5, 3)
                ctx.set_source_rgba(*fill_color, 0.65)
                ctx.fill()

    chart.set_draw_func(draw)
    return chart
