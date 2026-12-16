"""Room map layout (render.md, "Room map"): the room top-down in the room frame, compass rose, windows
with their facing, today's sun path, numbered plant markers and a legend. 1080 x 1350."""

from __future__ import annotations

import math

from plantnurse.domain.enums import Compass8, Language, LightBand, RoomKind, UnavailableReason, Wall
from plantnurse.domain.light_weather import compass8, wall_azimuth
from plantnurse.domain.render import MapPlant, RoomMapInput
from plantnurse.render import copy, theme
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
# Where the floor plan is fitted; the margins hold window labels. The bottom edge (800) keeps the
# label under wall C above the notes at y 852.
REGION = Box(140, 250, 940, 800)
MARKER_R = 20  # radius of a plant marker on the plan
LEGEND_ROWS = 11  # entries per legend column
LEGEND_COLUMNS = 3
LEGEND_MIN_NAME = 64  # px a legend row must keep for the plant name before its suffix is shortened
ROW_H = 32
STRIP_TOP = 430  # top of the white panel listing outdoor plants
STRIP_ROW_H = 38  # outdoor legend rows are taller: larger text and markers
FOOTER_Y = 1306  # top of the estimate footer
COMPASS_C = (952.0, 112.0)
COMPASS_R = 44.0


def north_vector(rotation_deg: float) -> tuple[float, float]:
    """North on the image: "up" (the room's +y, azimuth = rotation) turned counter-clockwise by the
    rotation. Image y runs downward, so up is (0, -1)."""
    r = math.radians(rotation_deg)
    return (-math.sin(r), -math.cos(r))


def room_to_pixel(
    x: float, y: float, depth: float, ox: float, oy: float, s: float
) -> tuple[float, float]:
    """The room-frame mapping of render.md: (x, y) is drawn at (ox + x s, oy + (depth - y) s)."""
    return (ox + x * s, oy + (depth - y) * s)


def sun_direction(azimuth_deg: float, rotation_deg: float) -> tuple[float, float]:
    """Pixel direction of a compass azimuth: theta = azimuth - rotation, clockwise from +y."""
    t = math.radians(azimuth_deg - rotation_deg)
    return (math.sin(t), -math.cos(t))


def band_word(band: LightBand | None, short: bool = False, lang: Language = Language.en) -> str:
    """The verdict word; `short` is the legend's fallback for a column too narrow for the full one."""
    if band:
        return copy.t(lang, f"verdict_short.{band.value}" if short else f"verdict.{band.value}")
    return copy.t(lang, "verdict.none" if short else "verdict.unavailable")


def relax_markers(
    points: list[tuple[float, float]], radius: float, bounds: Box, rounds: int = 300
) -> list[tuple[float, float]]:
    """Push markers apart until none overlaps (deterministic), keeping them inside bounds."""
    pts = [list(p) for p in points]
    gap = 2 * radius + 4
    for _ in range(rounds):
        moved = False
        for i in range(len(pts)):
            for j in range(i + 1, len(pts)):
                dx, dy = pts[j][0] - pts[i][0], pts[j][1] - pts[i][1]
                d = math.hypot(dx, dy)
                if d >= gap:
                    continue
                if d < 1e-6:
                    a = (
                        2.399963 * (i + 1) + j
                    )  # golden angle: coincident points part in a fixed order
                    dx, dy, d = math.cos(a), math.sin(a), 1.0
                push = (gap - d) / 2 + 0.01
                ux, uy = dx / d, dy / d
                pts[i][0] -= ux * push
                pts[i][1] -= uy * push
                pts[j][0] += ux * push
                pts[j][1] += uy * push
                moved = True
        for p in pts:
            p[0] = min(max(p[0], bounds.x0 + radius), bounds.x1 - radius)
            p[1] = min(max(p[1], bounds.y0 + radius), bounds.y1 - radius)
        if not moved:
            break
    return [(p[0], p[1]) for p in pts]


def _compass(b: Builder, rotation_deg: float, lang: Language) -> None:
    cx, cy = COMPASS_C
    b.circle(cx, cy, COMPASS_R, None, outline=theme.LINE, outline_width=3, role="compass_ring")
    nx, ny = north_vector(rotation_deg)
    ex, ey = -ny, nx  # east: north turned clockwise on the image
    tip = (cx + nx * (COMPASS_R - 4), cy + ny * (COMPASS_R - 4))
    base = (cx - nx * 8, cy - ny * 8)
    b.line(
        [(cx, cy), (cx - nx * (COMPASS_R - 8), cy - ny * (COMPASS_R - 8))],
        theme.MUTED,
        3,
        "south_tail",
    )
    b.polygon(
        [tip, (base[0] + ex * 11, base[1] + ey * 11), (base[0] - ex * 11, base[1] - ey * 11)],
        theme.ACCENT,
        "north_arrow",
    )
    for letter, (vx, vy) in (
        ("N", (nx, ny)),
        ("E", (ex, ey)),
        ("S", (-nx, -ny)),
        ("W", (-ex, -ey)),
    ):
        word = copy.compass_word(lang, Compass8(letter.lower()))
        size = theme.SIZE_SMALL if letter == "N" else theme.SIZE_TINY
        px, py = cx + vx * (COMPASS_R + 24), cy + vy * (COMPASS_R + 24)
        b.text(
            px,
            py - line_height(size) / 2,
            word,
            size,
            theme.ACCENT if letter == "N" else theme.MUTED,
            bold=True,
            align="center",
            role=f"compass_{letter}",
        )


def _marker(
    b: Builder, cx: float, cy: float, r: float, number: int, p: MapPlant | None, role: str
) -> None:
    band = p.band if p else None
    fill = theme.VERDICT_COLOR[band] if band else theme.UNKNOWN
    scorch = bool(p and p.scorch)
    b.circle(
        cx,
        cy,
        r,
        fill,
        outline=theme.SCORCH_COLOR if scorch else theme.WHITE,
        outline_width=4 if scorch else 2,
        role=role,
    )
    size = max(theme.SIZE_MIN, round(r * 1.0))
    b.text(
        cx,
        cy - line_height(size) / 2,
        str(number),
        size,
        theme.on_color(fill),
        bold=True,
        align="center",
        role=f"{role}_number",
    )
    br = r * 0.5
    b.circle(
        cx + r * 0.8,
        cy - r * 0.8,
        br,
        theme.WHITE,
        outline=fill,
        outline_width=1,
        role=f"{role}_badge",
    )
    b.icon(
        theme.VERDICT_ICON[band] if band else "unknown", cx + r * 0.8, cy - r * 0.8, br * 0.8, fill
    )


def _place_window_label(b: Builder, wall: Wall, label: str, along: float, box: Box) -> None:
    """Place a window's facing label just outside its wall; step outward until it hits nothing."""
    size = theme.SIZE_SMALL
    w, h = text_width(label, size, True), line_height(size)
    for step in range(5):
        d = 12 + step * (h + 4)
        if wall is Wall.A:
            x0, y0 = along - w / 2, box.y0 - d - h
        elif wall is Wall.C:
            x0, y0 = along - w / 2, box.y1 + d
        elif wall is Wall.B:
            x0, y0 = box.x1 + d, along - h / 2
        else:
            x0, y0 = box.x0 - d - w, along - h / 2
        cand = Box(x0, y0, x0 + w, y0 + h)
        if cand.inside(WIDTH, HEIGHT) and not any(cand.intersects(t.box) for t in b.spec.texts):
            break
    b.text(x0, y0, label, size, theme.WINDOW, bold=True, role="window_label")


def legend_marker_radius(row_h: float) -> float:
    """Marker plus its verdict badge (reaching 1.3 r up and right) must fit one row with a gap."""
    return float(int((row_h - 4) / 2.3))


def legend_shape(n: int, max_columns: int, rows: int) -> tuple[int, int]:
    """(columns, rows used) of a legend of n entries filled column by column: as few columns as the
    entries need, at most max_columns of rows rows each. The one source of the slot cap."""
    columns = max(1, min(max_columns, -(-n // rows)))
    return columns, max(1, min(n, rows))


def _legend(
    b: Builder,
    entries: list[tuple[int, MapPlant | None, str]],
    x0: float,
    y0: float,
    width: float,
    columns: int,
    rows: int,
    size: int,
    row_h: float = ROW_H,
    lang: Language = Language.en,
) -> int:
    """Numbered legend in columns: (number, plant, text) entries; plant None is a heading.
    Returns the rows it uses, so a panel can be sized from the same layout."""
    columns, used_rows = legend_shape(len(entries), columns, rows)
    cap = columns * rows
    shown = entries
    if len(entries) > cap:
        shown = [
            *entries[: cap - 1],
            (0, None, copy.t(lang, "map.more", count=len(entries) - cap + 1)),
        ]
    col_w = width / columns
    r = legend_marker_radius(row_h)
    for i, (number, plant, text) in enumerate(shown):
        col, row = divmod(i, rows)
        x, y = x0 + col * col_w, y0 + row * row_h
        if plant is None:
            b.text(
                x,
                y,
                ellipsize(text, size, col_w - 12, True),
                size,
                theme.MUTED,
                bold=True,
                role="legend_heading",
            )
            continue
        _marker(b, x + r + 2, y + row_h / 2 + 0.15 * r, r, number, plant, "legend_marker")
        room_w = col_w - 2 * r - 14
        name_w = text_width(text, size)
        for short in (False, True):  # the name comes first: shorten the suffix before the name
            scorch = copy.t(lang, "legend.scorch_short" if short else "legend.scorch")
            suffix = f" · {band_word(plant.band, short, lang)}" + (
                f" · {scorch}" if plant.scorch else ""
            )
            avail = room_w - text_width(suffix, size)
            if short or (avail >= LEGEND_MIN_NAME and name_w <= avail):
                break
        name = ellipsize(text, size, max(avail, text_width("…", size)))
        b.text(
            x + 2 * r + 12,
            y + (row_h - line_height(size)) / 2,
            name + suffix,
            size,
            role="legend_entry",
        )
    return used_rows


def build_room_map(inp: RoomMapInput, lang: Language = Language.en) -> Spec:
    b = Builder(WIDTH, HEIGHT)
    outdoor = inp.kind is RoomKind.outdoor
    size, lines = fit_lines(inp.name, 740, start=44, minimum=28, max_lines=2, bold=True)
    y = b.block(M, 40, lines, size, bold=True, role="title")
    sub = copy.t(lang, "map.subtitle_outdoor" if outdoor else "map.subtitle")
    b.text(
        M,
        y + 2,
        ellipsize(sub, theme.SIZE_TINY, 800),
        theme.SIZE_TINY,
        theme.MUTED,
        role="subtitle",
    )
    _compass(b, inp.rotation_deg, lang)
    numbered = [(i + 1, p) for i, p in enumerate(inp.plants)]
    if outdoor:
        facing = copy.compass_word(lang, compass8(inp.rotation_deg))
        b.text(
            M,
            230,
            copy.t(lang, "map.faces", facing=facing),
            44,
            theme.ACCENT,
            bold=True,
            role="facing",
        )
        b.text(M, 290, copy.t(lang, "map.north_note"), theme.SIZE_SMALL, theme.MUTED, role="note")
        b.text(
            M, 380, copy.t(lang, "map.outdoor"), theme.SIZE_HEADING, bold=True, role="strip_heading"
        )
        entries: list[tuple[int, MapPlant | None, str]] = [(n, p, p.nickname) for n, p in numbered]
        max_rows = int((FOOTER_Y - 16 - STRIP_TOP - 20 - 24) // STRIP_ROW_H)
        rows = max(1, min(max_rows, -(-len(entries) // 2)))  # two balanced columns
        _, used = legend_shape(len(entries), 2, rows)
        b.rect(
            Box(M, STRIP_TOP, WIDTH - M, STRIP_TOP + 20 + used * STRIP_ROW_H + 24),
            theme.PANEL,
            radius=theme.RADIUS,
            role="strip",
        )
        if not entries:
            b.text(
                M + 24,
                STRIP_TOP + 20,
                copy.t(lang, "map.no_plants"),
                theme.SIZE_BODY,
                theme.MUTED,
                role="empty",
            )
        _legend(
            b,
            entries,
            M + 24,
            STRIP_TOP + 20,
            WIDTH - 2 * M - 48,
            2,
            rows,
            theme.SIZE_SMALL,
            STRIP_ROW_H,
            lang,
        )
        b.text(
            M, 1306, copy.t(lang, "footer.estimate"), theme.SIZE_TINY, theme.MUTED, role="footer"
        )
        return b.spec

    s = min(REGION.width / inp.width_m, REGION.height / inp.depth_m)
    rw, rh = inp.width_m * s, inp.depth_m * s
    ox, oy = REGION.x0 + (REGION.width - rw) / 2, REGION.y0 + (REGION.height - rh) / 2
    room = Box(ox, oy, ox + rw, oy + rh)
    b.rect(room, theme.FLOOR, outline=theme.WALL, outline_width=6, role="floor")

    wins: list[tuple[Wall, str, float, Box]] = []
    for w in inp.windows:
        a, c = w.offset_m * s, (w.offset_m + w.width_m) * s
        t = 6
        if w.wall is Wall.A:
            box, along = Box(ox + a, oy - t, ox + c, oy + t), ox + (a + c) / 2
        elif w.wall is Wall.C:
            box, along = Box(ox + a, oy + rh - t, ox + c, oy + rh + t), ox + (a + c) / 2
        elif w.wall is Wall.B:
            box, along = (
                Box(ox + rw - t, oy + rh - c, ox + rw + t, oy + rh - a),
                oy + rh - (a + c) / 2,
            )
        else:
            box, along = Box(ox - t, oy + rh - c, ox + t, oy + rh - a), oy + rh - (a + c) / 2
        b.rect(box, theme.WINDOW, role=f"window:{w.wall.value}")
        label = copy.compass_word(lang, compass8(wall_azimuth(inp.rotation_deg, w.wall)))
        wins.append((w.wall, label, along, box))

    cx, cy = room.center
    note_lines: list[str] = []
    if inp.sun_path:
        r_sun = 0.42 * min(rw, rh)
        pts = [
            (
                cx + r_sun * sun_direction(p.azimuth_deg, inp.rotation_deg)[0],
                cy + r_sun * sun_direction(p.azimuth_deg, inp.rotation_deg)[1],
            )
            for p in inp.sun_path
        ]
        b.line(pts, theme.SUN, 5, "sun_path")
        for k, pt in enumerate(pts):
            if k in (0, len(pts) - 1):
                b.circle(
                    pt[0], pt[1], 7, theme.SUN, outline=theme.WHITE, outline_width=2, role="sun_end"
                )
        noon = max(range(len(pts)), key=lambda k: inp.sun_path[k].elevation_deg)
        b.icon("sun", pts[noon][0], pts[noon][1], 16, theme.SUN)
        note_lines.append(copy.t(lang, "map.sun_path", day=theme.long_date(inp.local_date, lang)))
    elif inp.sun_path_unavailable is not None:
        note_lines.append(copy.sun_path_unavailable_text(lang, inp.sun_path_unavailable))
    else:
        note_lines.append(copy.t(lang, "map.no_sunrise", day=theme.long_date(inp.local_date, lang)))
    if not inp.windows:
        note_lines.append(copy.t(lang, "map.no_windows"))

    positioned = [(n, p) for n, p in numbered if p.x_m is not None and p.y_m is not None]
    true_pts = [
        room_to_pixel(p.x_m or 0.0, p.y_m or 0.0, inp.depth_m, ox, oy, s) for _, p in positioned
    ]
    bounds = room if rw >= 6 * MARKER_R and rh >= 6 * MARKER_R else REGION
    spots = relax_markers(true_pts, MARKER_R, bounds)
    for (n, p), true, spot in zip(positioned, true_pts, spots, strict=True):
        if math.hypot(true[0] - spot[0], true[1] - spot[1]) > 2:
            b.line([true, spot], theme.MUTED, 2, "leader")
            b.circle(true[0], true[1], 3, theme.MUTED, role="true_position")
        _marker(b, spot[0], spot[1], MARKER_R, n, p, "marker")

    for wall, label, along, box in wins:
        _place_window_label(b, wall, label, along, box)

    y = 852.0
    for line in note_lines:
        b.text(
            M,
            y,
            ellipsize(line, theme.SIZE_TINY, WIDTH - 2 * M),
            theme.SIZE_TINY,
            theme.MUTED,
            role="note",
        )
        y += 25
    b.text(M, y + 4, copy.t(lang, "map.plants"), theme.SIZE_SMALL, bold=True, role="legend_title")
    entries = [(n, p, p.nickname) for n, p in positioned]
    unplaced = [(n, p) for n, p in numbered if p.x_m is None or p.y_m is None]
    if unplaced:
        entries.append((0, None, copy.t(lang, "map.unplaced")))
        entries += [(n, p, p.nickname) for n, p in unplaced]
    if not entries:
        b.text(
            M, y + 40, copy.t(lang, "map.no_plants"), theme.SIZE_SMALL, theme.MUTED, role="empty"
        )
    _legend(
        b,
        entries,
        M,
        y + 38,
        WIDTH - 2 * M,
        LEGEND_COLUMNS,
        LEGEND_ROWS,
        theme.SIZE_TINY,
        lang=lang,
    )
    b.text(M, 1306, copy.t(lang, "footer.estimate"), theme.SIZE_TINY, theme.MUTED, role="footer")
    return b.spec


__all__ = ["UnavailableReason", "build_room_map", "north_vector", "relax_markers", "room_to_pixel"]
