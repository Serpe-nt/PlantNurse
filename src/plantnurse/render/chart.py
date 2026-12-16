"""Sun chart layout (render.md, "Sun chart"): twelve bars of mean daily light on the level plane at
canopy height, the two class thresholds, direct-sun hours, the growing season and the current month.
1080 x 1080. Every light value is labelled an estimate."""

from __future__ import annotations

import math

from plantnurse.domain.enums import HeightSource, Language
from plantnurse.domain.render import SunChartInput
from plantnurse.i18n import fmt_number
from plantnurse.render import copy, theme
from plantnurse.render.layout import Box, Builder, Spec, ellipsize, fit_lines, line_height

WIDTH, HEIGHT = 1080, 1080
M = theme.MARGIN
PLOT = Box(112, 340, 840, 660)  # the bars; thresholds are labelled in the margin to its right
SUN_PLOT = Box(112, 770, 840, 890)  # the direct-sun hours series below it
BAR_LIGHT = (150, 192, 166)  # bars of months outside the growing season
BAR_GREEN = theme.ACCENT  # bars of the growing season
TILT = (60, 90, 160)  # the tilted-plane diamonds


def fmt(value: float, lang: Language = Language.en) -> str:
    """A threshold or axis value with at most one decimal (a decimal comma in Ukrainian)."""
    return copy.number(lang, value)


def nice_step(top: float, ticks: int = 5) -> float:
    raw = max(top, 1e-9) / ticks
    mag = 10.0 ** math.floor(math.log10(raw))
    for k in (1, 2, 2.5, 5, 10):
        if raw <= k * mag:
            return k * mag
    return 10 * mag


def footer_lines(inp: SunChartInput, lang: Language = Language.en) -> list[str]:
    lines = [copy.t(lang, "footer.estimate")]
    if inp.profile_reviewed is False:
        lines.append(copy.estimate(lang, copy.t(lang, "footer.unreviewed")))
    if inp.height_source is HeightSource.default:
        lines.append(copy.estimate(lang, copy.t(lang, "footer.height")))
    return lines


def _footer(b: Builder, inp: SunChartInput, y: float, lang: Language) -> None:
    for line in footer_lines(inp, lang):
        b.text(M, y, line, theme.SIZE_SMALL, theme.MUTED, role="footer")
        y += line_height(theme.SIZE_SMALL) + 2


def _title(b: Builder, inp: SunChartInput, subtitle: str) -> None:
    b.text(M, 36, ellipsize(inp.nickname, 44, WIDTH - 2 * M, True), 44, bold=True, role="title")
    b.text(M, 94, subtitle, theme.SIZE_SMALL, theme.MUTED, role="subtitle")


def _not_available(inp: SunChartInput, lang: Language) -> Spec:
    b = Builder(WIDTH, HEIGHT)
    _title(b, inp, copy.t(lang, "chart.title"))
    reason = inp.unavailable
    assert reason is not None
    b.rect(Box(M, 200, WIDTH - M, 700), theme.PANEL, radius=theme.RADIUS, role="card")
    b.circle(WIDTH / 2, 330, 50, None, outline=theme.UNKNOWN, outline_width=6, role="icon")
    b.icon("sun", WIDTH / 2, 330, 36, theme.UNKNOWN)
    text = copy.unavailable_text(lang, reason)
    size, lines = fit_lines(text, WIDTH - 2 * M - 80, start=40, minimum=24, max_lines=1, bold=True)
    y = 430.0
    for line in lines:
        b.text(WIDTH / 2, y, line, size, theme.INK, bold=True, align="center", role="not_available")
        y += line_height(size)
    _footer(b, inp, 940, lang)
    return b.spec


def build_sun_chart(inp: SunChartInput, lang: Language = Language.en) -> Spec:
    if inp.unavailable is not None or not inp.months:
        return _not_available(inp, lang)
    b = Builder(WIDTH, HEIGHT)
    _title(b, inp, copy.estimate(lang, copy.t(lang, "chart.subtitle")))

    # legend
    ly = 138.0
    rows = [
        (
            "bar",
            copy.t(
                lang,
                "chart.legend_level",
                height=fmt_number(lang, inp.canopy_height_m, 1),
            ),
        ),
        ("season", copy.t(lang, "chart.legend_season")),
        ("diamond", copy.t(lang, "chart.legend_tilted")),
    ]
    for kind, text in rows:
        cy = ly + line_height(theme.SIZE_TINY) / 2
        if kind == "bar":
            b.rect(Box(M, cy - 8, M + 28, cy + 8), BAR_GREEN, role="legend_swatch")
        elif kind == "season":
            b.rect(Box(M, cy - 4, M + 28, cy + 4), BAR_GREEN, role="legend_swatch")
        else:
            _diamond(b, M + 14, cy, 8, "legend_swatch")
        b.text(
            M + 44,
            ly,
            ellipsize(text, theme.SIZE_TINY, WIDTH - 2 * M - 44),
            theme.SIZE_TINY,
            role="legend",
        )
        ly += 36

    months = inp.months
    top = max(
        [m.dli_level for m in months]
        + [m.dli_tilted for m in months]
        + [v * 1.15 for v in (inp.good_growth, inp.survival) if v is not None]
        + [1.0]
    )
    step = nice_step(top)
    ymax = math.ceil(top / step - 1e-9) * step

    def yv(v: float) -> float:
        return PLOT.y1 - (v / ymax) * PLOT.height

    col = PLOT.width / 12
    cur = inp.current_month
    if 1 <= cur <= 12:
        cx = PLOT.x0 + (cur - 0.5) * col
        b.rect(
            Box(cx - col / 2 + 2, PLOT.y0, cx + col / 2 - 2, PLOT.y1),
            (230, 240, 233),
            role="current_column",
        )
    v = 0.0
    while v <= ymax + 1e-9:
        y = yv(v)
        b.line([(PLOT.x0, y), (PLOT.x1, y)], theme.LINE, 1, "grid")
        b.text(
            PLOT.x0 - 10,
            y - line_height(theme.SIZE_MIN) / 2,
            fmt(v, lang),
            theme.SIZE_MIN,
            theme.MUTED,
            align="right",
            role="y_tick",
        )
        v += step
    season = set(inp.growing_season_months)
    for m in months:
        cx = PLOT.x0 + (m.month - 0.5) * col
        role = "bar_season" if m.month in season else "bar"
        if m.dli_level > 0:
            b.rect(
                Box(cx - 20, yv(m.dli_level), cx + 20, PLOT.y1),
                BAR_GREEN if m.month in season else BAR_LIGHT,
                role=role,
            )
        b.text(
            cx,
            PLOT.y1 + 8,
            copy.t(lang, f"chart.month_{m.month}"),
            theme.SIZE_TINY,
            theme.INK if m.month == cur else theme.MUTED,
            bold=m.month == cur,
            align="center",
            role="month",
        )
        if m.month in season:
            b.rect(
                Box(cx - 20, PLOT.y1 + 38, cx + 20, PLOT.y1 + 46), BAR_GREEN, role="growing_season"
            )
        _diamond(b, cx, yv(m.dli_tilted), 7, "tilted")
    b.line([(PLOT.x0, PLOT.y1), (PLOT.x1, PLOT.y1)], theme.INK, 2, "axis")
    if 1 <= cur <= 12:
        cx = PLOT.x0 + (cur - 0.5) * col
        b.text(
            cx,
            PLOT.y0 - 30,
            copy.t(lang, "chart.now"),
            theme.SIZE_TINY,
            theme.ACCENT,
            bold=True,
            align="center",
            role="now",
        )
        b.polygon(
            [(cx - 8, PLOT.y0 - 8), (cx + 8, PLOT.y0 - 8), (cx, PLOT.y0 + 2)],
            theme.ACCENT,
            "current_month",
        )

    # thresholds, labelled in the right margin and nudged apart when close
    # (code, value): the code picks the colour and the role; the words come from the catalog
    lines = [
        (code, v)
        for code, v in (("good_growth", inp.good_growth), ("survival", inp.survival))
        if v is not None
    ]
    last_bottom = -1e9
    for code, value in sorted(lines, key=lambda t: -t[1]):
        y = yv(value)
        label = copy.t(lang, f"chart.{code}")
        color = theme.GOOD_LINE if code == "good_growth" else theme.SURVIVAL_LINE
        role_name = copy.t(
            Language.en, f"chart.{code}"
        )  # roles stay English: tests and tools key on them
        b.dashed((PLOT.x0, y), (PLOT.x1, y), color, 3, 16, f"threshold:{role_name}")
        ty = max(y - line_height(theme.SIZE_TINY) / 2, last_bottom + 2)
        b.text(
            PLOT.x1 + 10,
            ty,
            f"{label} {fmt(value, lang)}",
            theme.SIZE_TINY,
            color,
            bold=True,
            role="threshold_label",
        )
        last_bottom = ty + line_height(theme.SIZE_TINY)
    if inp.light_class is None:
        b.text(
            PLOT.x1 + 10,
            PLOT.y0,
            copy.t(lang, "chart.no_species"),
            theme.SIZE_TINY,
            theme.MUTED,
            role="no_thresholds",
        )
        b.text(
            PLOT.x1 + 10,
            PLOT.y0 + 24,
            copy.t(lang, "chart.no_thresholds"),
            theme.SIZE_TINY,
            theme.MUTED,
            role="no_thresholds",
        )

    # direct-sun hours
    b.text(
        M,
        SUN_PLOT.y0 - 40,
        copy.t(lang, "chart.sun_title"),
        theme.SIZE_SMALL,
        bold=True,
        role="sun_title",
    )
    hmax = max(1, math.ceil(max(m.sun_hours for m in months)))

    def yh(h: float) -> float:
        return SUN_PLOT.y1 - (h / hmax) * SUN_PLOT.height

    for h in (0, hmax):
        b.line([(SUN_PLOT.x0, yh(h)), (SUN_PLOT.x1, yh(h))], theme.LINE, 1, "grid")
        b.text(
            SUN_PLOT.x0 - 10,
            yh(h) - line_height(theme.SIZE_MIN) / 2,
            copy.t(lang, "chart.hours", hours=h),
            theme.SIZE_MIN,
            theme.MUTED,
            align="right",
            role="y_tick",
        )
    pts = [(PLOT.x0 + (m.month - 0.5) * col, yh(m.sun_hours)) for m in months]
    b.line(pts, theme.SUN, 4, "sun_hours")
    for p in pts:
        b.circle(
            p[0], p[1], 6, theme.SUN, outline=theme.WHITE, outline_width=2, role="sun_hours_point"
        )
    _footer(b, inp, 930, lang)
    return b.spec


def _diamond(b: Builder, cx: float, cy: float, r: float, role: str) -> None:
    pts = [(cx, cy - r), (cx + r, cy), (cx, cy + r), (cx - r, cy)]
    b.polygon(pts, theme.WHITE, role)
    b.line([*pts, pts[0]], TILT, 2, role)
