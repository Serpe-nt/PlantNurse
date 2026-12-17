"""Plant card layout (render.md, "Plant card"): photo, name, species, status, light, next action, last
watering, open risks. 1080 x 1350."""

from __future__ import annotations

import math

from plantnurse.domain.enums import DecisionAction, Language
from plantnurse.domain.render import PlaceholderRef, PlantCardInput
from plantnurse.render import copy, theme
from plantnurse.render.constants import CARD_RISKS_SHOWN
from plantnurse.render.layout import (
    Box,
    Builder,
    Spec,
    ellipsize,
    fit_lines,
    line_height,
    text_width,
)

WIDTH, HEIGHT = 1080, 1350
M = theme.MARGIN
PHOTO_BOX = Box(M, M, WIDTH - M, M + 660)
PANEL_BOX = Box(M, PHOTO_BOX.y1 + 20, WIDTH - M, HEIGHT - M)
INNER_X = M + 36
INNER_W = WIDTH - 2 * (M + 36)


def species_text(inp: PlantCardInput, lang: Language = Language.en) -> str:
    s = inp.species
    if s.state == "not_identified" or not s.name:
        return copy.t(lang, "card.species_none")
    return s.name if s.state == "confirmed" else copy.estimate(lang, s.name)


def species_line(inp: PlantCardInput, lang: Language = Language.en) -> str:
    """species_text fitted to the line; a long estimated name is cut, never its label (rule 9)."""
    text = species_text(inp, lang)
    name = inp.species.name
    if inp.species.state != "estimate" or not name or not text.startswith(name):
        return ellipsize(text, theme.SIZE_BODY, INNER_W)
    suffix = text[len(name) :]
    room = INNER_W - text_width(suffix, theme.SIZE_BODY)
    return ellipsize(name, theme.SIZE_BODY, room) + suffix


def watering_text(inp: PlantCardInput, lang: Language = Language.en) -> str:
    w = inp.last_watering
    if w is None:
        return copy.t(lang, "card.watering_unknown")
    day = copy.day(lang, w.on)
    if w.reported:
        return copy.t(lang, "card.watered_reported", day=day)
    if w.member_name:
        return copy.t(lang, "card.watered_by", day=day, name=w.member_name)
    return copy.t(lang, "card.watered", day=day)


def next_text(inp: PlantCardInput, lang: Language = Language.en) -> str | None:
    if inp.archived:
        return copy.t(lang, "card.archived_note")
    n = inp.next_action
    if n is None:
        return None
    text = copy.t(lang, "card.next", action=copy.action_word(lang, n.action, n.medium))
    if n.action is DecisionAction.water and n.amount_ml:
        text += copy.t(lang, "card.next_amount", ml=n.amount_ml)
    return text


def light_text(inp: PlantCardInput, lang: Language = Language.en) -> str:
    light = inp.light
    if light.no_species:
        return copy.t(lang, "needs_species")
    if light.unavailable is not None:
        return copy.unavailable_text(lang, light.unavailable)
    if light.band is None:
        return copy.t(lang, "unavailable.service_unavailable")
    verdict = copy.verdict_word(lang, light.band)
    return copy.estimate(lang, copy.t(lang, "card.light", verdict=verdict))


def _leaf(
    cx: float, cy: float, length: float, width: float, angle_deg: float
) -> list[tuple[float, float]]:
    """A leaf outline: an ellipse of the given size, rotated by angle (0 = pointing up)."""
    a = math.radians(angle_deg)
    pts = []
    for k in range(24):
        t = 2 * math.pi * k / 24
        ex, ey = width / 2 * math.cos(t), length / 2 * math.sin(t)
        pts.append(
            (cx + ex * math.cos(a) + ey * math.sin(a), cy - ey * math.cos(a) + ex * math.sin(a))
        )
    return pts


def draw_placeholder(b: Builder, box: Box) -> None:
    """The built-in placeholder: a leafy plant in a pot on a soft green field."""
    b.rect(box, (226, 238, 228), radius=theme.RADIUS, role="placeholder")
    cx, base = (box.x0 + box.x1) / 2, box.y1 - 90
    unit = min(box.width, box.height) / 600
    for angle, dx, length in (
        (-50, -110, 260),
        (-22, -50, 320),
        (0, 0, 360),
        (24, 55, 310),
        (52, 115, 250),
    ):
        top = base - 60 * unit - length * unit / 2
        b.polygon(
            _leaf(cx + dx * unit, top, length * unit, 90 * unit, angle), theme.ACCENT, "placeholder"
        )
    pot = [
        (cx - 110 * unit, base - 60 * unit),
        (cx + 110 * unit, base - 60 * unit),
        (cx + 80 * unit, base + 60 * unit),
        (cx - 80 * unit, base + 60 * unit),
    ]
    b.polygon(pot, (196, 120, 82), "placeholder")


def build_plant_card(inp: PlantCardInput, lang: Language = Language.en) -> Spec:
    b = Builder(WIDTH, HEIGHT)
    backdrop = inp.backdrop is not None
    if inp.backdrop is not None:
        b.image(Box(0, 0, WIDTH, HEIGHT), inp.backdrop, role="backdrop")
    panel = theme.PANEL_SOFT if backdrop else theme.PANEL
    b.rect(PHOTO_BOX, theme.LINE, radius=theme.RADIUS, role="photo_frame")
    if isinstance(inp.image, PlaceholderRef):
        draw_placeholder(b, PHOTO_BOX)
    b.image(PHOTO_BOX, inp.image, radius=theme.RADIUS, role="photo")
    x = PHOTO_BOX.x0 + 24
    status = b.badge(
        x,
        PHOTO_BOX.y0 + 24,
        copy.status_word(lang, inp.status),
        theme.SIZE_SMALL,
        theme.STATUS_COLOR[inp.status],
        theme.STATUS_ICON[inp.status],
        role="status",
    )
    if inp.archived:
        b.badge(
            status.x1 + 12,
            PHOTO_BOX.y0 + 24,
            copy.t(lang, "card.archived"),
            theme.SIZE_SMALL,
            theme.UNKNOWN,
            None,
            role="archived",
        )

    b.rect(PANEL_BOX, panel, radius=theme.RADIUS, role="panel")
    y = PANEL_BOX.y0 + 24
    size, lines = fit_lines(
        inp.nickname, INNER_W, start=theme.SIZE_TITLE, minimum=34, max_lines=2, bold=True
    )
    y = b.block(INNER_X, y, lines, size, bold=True, role="name")
    b.text(
        INNER_X,
        y + 2,
        species_line(inp, lang),
        theme.SIZE_BODY,
        theme.MUTED,
        role="species",
    )
    y += line_height(theme.SIZE_BODY) + 4
    if inp.room_name:
        b.text(
            INNER_X,
            y,
            ellipsize(inp.room_name, theme.SIZE_SMALL, INNER_W),
            theme.SIZE_SMALL,
            theme.MUTED,
            role="room",
        )
        y += line_height(theme.SIZE_SMALL)
    y += 22

    light = inp.light
    r = 20
    fill = theme.VERDICT_COLOR[light.band] if light.band else theme.UNKNOWN
    icon = theme.VERDICT_ICON[light.band] if light.band else "unknown"
    lines = fit_lines(
        light_text(inp, lang),
        INNER_W - 2 * r - 16,
        start=theme.SIZE_BODY,
        minimum=24,
        max_lines=2,
        bold=True,
    )[1]
    height = max(2 * r, len(lines) * line_height(theme.SIZE_BODY))
    b.circle(
        INNER_X + r,
        y + height / 2,
        r,
        fill if light.band else None,
        outline=None if light.band else fill,
        outline_width=0 if light.band else 3,
    )
    b.icon(icon, INNER_X + r, y + height / 2, r * 0.7, theme.on_color(fill) if light.band else fill)
    y = (
        b.block(
            INNER_X + 2 * r + 16,
            y + (height - len(lines) * line_height(theme.SIZE_BODY)) / 2,
            lines,
            theme.SIZE_BODY,
            bold=True,
            role="light",
        )
        + (height - len(lines) * line_height(theme.SIZE_BODY)) / 2
    )
    if light.scorch:
        chip = b.badge(
            INNER_X,
            y + 8,
            copy.t(lang, "card.scorch"),
            theme.SIZE_SMALL,
            theme.SCORCH_COLOR,
            "warn",
            role="scorch",
        )
        y = chip.y1 + 8
    y += 14
    nxt = next_text(inp, lang)
    if nxt:
        b.text(INNER_X, y, ellipsize(nxt, theme.SIZE_BODY, INNER_W), theme.SIZE_BODY, role="next")
        y += line_height(theme.SIZE_BODY) + 12
    b.text(
        INNER_X,
        y,
        ellipsize(watering_text(inp, lang), theme.SIZE_BODY, INNER_W),
        theme.SIZE_BODY,
        role="watering",
    )
    y += line_height(theme.SIZE_BODY) + 22

    if inp.risks:
        b.text(
            INNER_X,
            y,
            copy.t(lang, "card.risks"),
            theme.SIZE_SMALL,
            theme.MUTED,
            role="risks_heading",
        )
        y += line_height(theme.SIZE_SMALL) + 4
        labels = [copy.risk_label(lang, k) for k in inp.risks[:CARD_RISKS_SHOWN]]
        more = len(inp.risks) - CARD_RISKS_SHOWN
        chips = [(label, theme.ACCENT) for label in labels]
        if more > 0:
            chips.append((copy.t(lang, "card.more", count=more), theme.UNKNOWN))
        x = INNER_X
        for label, color in chips:
            width = text_width(label, theme.SIZE_TINY, True) + 28
            if x + width > INNER_X + INNER_W and x > INNER_X:
                x = INNER_X
                y += line_height(theme.SIZE_TINY) + 12 + 8
            chip = b.badge(x, y, label, theme.SIZE_TINY, color, None, role="risk")
            x = chip.x1 + 10
    return b.spec
