"""Health timeline layout (render.md, "Health timeline"): dated photo thumbnails, a status ribbon and
ticks for care events on one time axis. Household photos only. 1080 x 1350."""

from __future__ import annotations

from datetime import date, timedelta

from plantnurse.domain.enums import CareKind, Language, PlantStatus
from plantnurse.domain.errors import ValidationFailed
from plantnurse.domain.render import HealthTimelineInput, PhotoRef
from plantnurse.render import copy, theme
from plantnurse.render.layout import Box, Builder, Spec, ellipsize, line_height, text_width

WIDTH, HEIGHT = 1080, 1350
M = theme.MARGIN
AXIS_X0, AXIS_X1 = 262.0, 1032.0  # the time axis; labels sit in the column to its left
THUMB = 186  # thumbnail edge
THUMBS_PER_ROW = 5


def check_household_photos(inp: HealthTimelineInput) -> None:
    """The timeline draws real household photos only (render.md): anything else is refused."""
    for item in inp.photos:
        if not isinstance(item.photo, PhotoRef) or item.photo.type != "photo":
            raise ValidationFailed("photos", "not_a_household_photo")


def status_segments(inp: HealthTimelineInput) -> list[tuple[date, date, PlantStatus]]:
    """[(first day, last day, status)] covering start_on..end_on, built from the change marks."""
    marks: list[tuple[date, PlantStatus]] = [(inp.start_on, inp.initial_status)]
    for m in inp.status_changes:
        marks.append((min(max(m.on, inp.start_on), inp.end_on), m.status))
    out: list[tuple[date, date, PlantStatus]] = []
    for i, (day, status) in enumerate(marks):
        nxt = marks[i + 1][0] if i + 1 < len(marks) else inp.end_on + timedelta(days=1)
        if nxt > day:
            out.append((day, nxt - timedelta(days=1), status))
    return out


def build_health_timeline(inp: HealthTimelineInput, lang: Language = Language.en) -> Spec:
    check_household_photos(inp)
    b = Builder(WIDTH, HEIGHT)
    b.text(M, 40, ellipsize(inp.nickname, 44, WIDTH - 2 * M, True), 44, bold=True, role="title")
    span = copy.t(
        lang,
        "timeline.title",
        start=theme.short_date(inp.start_on, lang),
        end=theme.short_date(inp.end_on, lang),
    )
    b.text(M, 98, span, theme.SIZE_SMALL, theme.MUTED, role="subtitle")
    total = (inp.end_on - inp.start_on).days + 1

    def x_of(day: date, frac: float = 0.0) -> float:
        return AXIS_X0 + ((day - inp.start_on).days + frac) / total * (AXIS_X1 - AXIS_X0)

    y = 150.0
    b.text(M, y, copy.t(lang, "timeline.photos"), theme.SIZE_BODY, bold=True, role="heading")
    y += line_height(theme.SIZE_BODY) + 8
    if not inp.photos:
        b.text(
            M, y, copy.t(lang, "timeline.no_photos"), theme.SIZE_SMALL, theme.MUTED, role="empty"
        )
        y += line_height(theme.SIZE_SMALL)
    gap = (WIDTH - 2 * M - THUMBS_PER_ROW * THUMB) / (THUMBS_PER_ROW - 1)
    for i, item in enumerate(inp.photos):
        row, col = divmod(i, THUMBS_PER_ROW)
        x = M + col * (THUMB + gap)
        ty = y + row * (THUMB + line_height(theme.SIZE_TINY) + 14)
        b.rect(Box(x, ty, x + THUMB, ty + THUMB), theme.LINE, radius=14, role="thumb_frame")
        b.image(Box(x, ty, x + THUMB, ty + THUMB), item.photo, radius=14, role="thumb")
        b.text(
            x + THUMB / 2,
            ty + THUMB + 4,
            theme.short_date(item.on, lang),
            theme.SIZE_TINY,
            theme.MUTED,
            align="center",
            role="photo_date",
        )
    if inp.photos:
        rows = (len(inp.photos) + THUMBS_PER_ROW - 1) // THUMBS_PER_ROW
        y += rows * (THUMB + line_height(theme.SIZE_TINY) + 14)
    y += 16

    b.text(M, y, copy.t(lang, "timeline.status"), theme.SIZE_BODY, bold=True, role="heading")
    y += line_height(theme.SIZE_BODY) + 8
    ribbon = Box(AXIS_X0, y, AXIS_X1, y + 54)
    b.rect(ribbon, theme.LINE, role="ribbon_base")
    for first, last, status in status_segments(inp):
        seg = Box(x_of(first), y, x_of(last, 1.0), y + 54)
        color = theme.STATUS_COLOR[status]
        b.rect(seg, color, role=f"ribbon:{status.value}")
        word = copy.status_word(lang, status)
        ink = theme.on_color(color)
        if 30 <= seg.width < text_width(word, theme.SIZE_TINY, True) + 56:
            b.icon(theme.STATUS_ICON[status], (seg.x0 + seg.x1) / 2, y + 27, 12, ink)
        elif seg.width >= text_width(word, theme.SIZE_TINY, True) + 56:
            b.icon(theme.STATUS_ICON[status], seg.x0 + 22, y + 27, 12, ink)
            b.text(
                seg.x0 + 40,
                y + 27 - line_height(theme.SIZE_TINY) / 2,
                word,
                theme.SIZE_TINY,
                ink,
                bold=True,
                role="ribbon_word",
            )
    b.text(
        M,
        y + 27 - line_height(theme.SIZE_SMALL) / 2,
        copy.t(lang, "timeline.health"),
        theme.SIZE_SMALL,
        theme.MUTED,
        role="row_label",
    )
    y = ribbon.y1 + 6
    ticks = max(2, min(6, int((AXIS_X1 - AXIS_X0) // 130)))
    days = sorted(
        {inp.start_on + timedelta(days=round(i * (total - 1) / (ticks - 1))) for i in range(ticks)}
    )
    for day in days:
        x = x_of(day, 0.5)
        b.line([(x, y), (x, y + 8)], theme.MUTED, 2, "axis_tick")
        b.text(
            x,
            y + 10,
            theme.short_date(day, lang),
            theme.SIZE_MIN,
            theme.MUTED,
            align="center",
            role="axis_label",
        )
    y += 10 + line_height(theme.SIZE_MIN) + 10
    x = M
    for status in PlantStatus:
        color = theme.STATUS_COLOR[status]
        word = copy.status_word(lang, status)
        b.rect(Box(x, y, x + 34, y + 34), color, radius=8, role="status_legend_swatch")
        b.icon(theme.STATUS_ICON[status], x + 17, y + 17, 10, theme.on_color(color))
        b.text(
            x + 44,
            y + 17 - line_height(theme.SIZE_TINY) / 2,
            word,
            theme.SIZE_TINY,
            role="status_legend",
        )
        x += 44 + text_width(word, theme.SIZE_TINY) + 30
    y += 34 + 28

    b.text(M, y, copy.t(lang, "timeline.care"), theme.SIZE_BODY, bold=True, role="heading")
    y += line_height(theme.SIZE_BODY) + 8
    by_kind: dict[CareKind, set[date]] = {}
    for tick in inp.care_ticks:
        by_kind.setdefault(tick.kind, set()).add(tick.on)
    if not by_kind:
        b.text(M, y, copy.t(lang, "timeline.no_care"), theme.SIZE_SMALL, theme.MUTED, role="empty")
    kinds = [k for k in CareKind if k in by_kind]
    if kinds:
        row_h = min(34, int((HEIGHT - M - y) // len(kinds)))
        size = max(theme.SIZE_MIN, min(theme.SIZE_TINY, row_h - 8))
        room = AXIS_X0 - M - 12
        words = {kind: copy.care_word(lang, kind) for kind in kinds}
        # a longer language shrinks all labels together (never below SIZE_MIN), so no word is cut
        while size > theme.SIZE_MIN and any(text_width(w, size) > room for w in words.values()):
            size -= 1
        for i, kind in enumerate(kinds):
            ry = y + i * row_h
            label = ellipsize(words[kind], size, room)
            b.text(M, ry + (row_h - line_height(size)) / 2, label, size, role="care_label")
            b.line(
                [(AXIS_X0, ry + row_h - 2), (AXIS_X1, ry + row_h - 2)], theme.LINE, 1, "care_row"
            )
            for day in sorted(by_kind[kind]):
                cx = x_of(day, 0.5)
                b.rect(
                    Box(cx - 2, ry + 3, cx + 2, ry + row_h - 5),
                    theme.ACCENT,
                    role=f"care_tick:{kind.value}",
                )
    return b.spec
