"""Acceptance 6 and 11: the sun chart's lines, legend, marked months, estimate labels and the
not-available card."""

from __future__ import annotations

import pytest

from plantnurse.domain.enums import HeightSource, LightClass, UnavailableReason
from plantnurse.domain.render import SunChartInput
from plantnurse.render import theme
from plantnurse.render.chart import PLOT, build_sun_chart
from plantnurse.render.layout import Line, Polygon, Rect, Spec
from tests.render import factories as f
from tests.render.conftest import World


def texts(spec: Spec, role: str = "") -> list[str]:
    return [t.text for t in spec.texts if not role or t.role == role]


def month_of(x: float) -> int:
    return int((x - PLOT.x0) // (PLOT.width / 12)) + 1


def tick_y(spec: Spec, label: str) -> float:
    ticks = [
        t for t in spec.texts if t.role == "y_tick" and t.text == label and t.box.y0 < PLOT.y1 + 20
    ]
    return ticks[0].box.center[1]


def test_medium_class_lines_legend_season_and_current_month() -> None:
    spec = build_sun_chart(f.chart(months=f.months(f.MEDIUM_YEAR)))
    lines = {
        i.role: i for i in spec.items if isinstance(i, Line) and i.role.startswith("threshold:")
    }
    assert set(lines) == {"threshold:Good growth", "threshold:Survival"}
    # the lines sit at 1 and 3 on the axis whose ticks are drawn
    assert lines["threshold:Survival"].points[0][1] == pytest.approx(tick_y(spec, "1"), abs=1.0)
    assert lines["threshold:Good growth"].points[0][1] == pytest.approx(tick_y(spec, "3"), abs=1.0)
    assert {"Survival 1", "Good growth 3"} <= set(texts(spec, "threshold_label"))
    assert any(t.startswith("Level plane at canopy height (1.2 m)") for t in texts(spec, "legend"))
    season = [i for i in spec.of_role("growing_season") if isinstance(i, Rect)]
    assert sorted(month_of(r.box.center[0]) for r in season) == [4, 5, 6, 7, 8, 9]
    (now,) = spec.of_role("current_month")
    assert isinstance(now, Polygon)
    assert month_of(sum(p[0] for p in now.points) / 3) == 12
    assert "Now" in texts(spec, "now")


def test_the_six_brightest_months_are_the_marked_ones() -> None:
    values = [5, 1, 9, 2, 8, 3, 7, 4, 6, 0.5, 0.2, 0.1]
    spec = build_sun_chart(
        f.chart(months=f.months(values), growing_season_months=(1, 3, 5, 7, 9, 8))
    )
    marked = sorted(
        month_of(r.box.center[0]) for r in spec.of_role("growing_season") if isinstance(r, Rect)
    )
    assert marked == [1, 3, 5, 7, 8, 9]
    dark = {month_of(r.box.center[0]) for r in spec.of_role("bar") if isinstance(r, Rect)}
    assert dark == {2, 4, 6, 10, 11, 12}


def test_the_bars_are_the_level_plane_never_the_tilted_value() -> None:
    level = [1.0] * 12
    tilted = [4.0] * 12
    spec = build_sun_chart(f.chart(months=f.months(level, tilted)))
    bars = [i for i in spec.items if isinstance(i, Rect) and i.role in ("bar", "bar_season")]
    assert len(bars) == 12
    one = tick_y(spec, "1")
    for bar in bars:
        assert bar.box.y0 == pytest.approx(one, abs=1.0)  # the top of each bar is at 1, not at 4
    diamonds = [i for i in spec.items if isinstance(i, Polygon) and i.role == "tilted"]
    assert len(diamonds) == 12
    assert any("facing the window" in t for t in texts(spec, "legend"))


def test_estimate_labels() -> None:
    plain = texts(
        build_sun_chart(f.chart(profile_reviewed=True, height_source=HeightSource.entered)),
        "footer",
    )
    assert plain == [theme.ESTIMATE_FOOTER]
    both = texts(
        build_sun_chart(f.chart(profile_reviewed=False, height_source=HeightSource.default)),
        "footer",
    )
    assert both == [theme.ESTIMATE_FOOTER, theme.UNREVIEWED_FOOTER, theme.DEFAULT_HEIGHT_FOOTER]
    only_profile = texts(build_sun_chart(f.chart(profile_reviewed=False)), "footer")
    assert only_profile == [
        theme.ESTIMATE_FOOTER,
        "Thresholds from an unreviewed species profile (estimate)",
    ]
    only_height = texts(build_sun_chart(f.chart(height_source=HeightSource.default)), "footer")
    assert only_height == [theme.ESTIMATE_FOOTER, "Height not entered (estimate)"]
    preset = texts(build_sun_chart(f.chart(height_source=HeightSource.preset)), "footer")
    assert preset == [theme.ESTIMATE_FOOTER]


def test_no_species_profile_draws_bars_without_threshold_lines() -> None:
    spec = build_sun_chart(
        f.chart(light_class=None, survival=None, good_growth=None, profile_reviewed=None)
    )
    assert not [i for i in spec.items if isinstance(i, Line) and i.role.startswith("threshold:")]
    assert len(spec.of_role("bar")) + len(spec.of_role("bar_season")) == 12
    assert theme.ESTIMATE_FOOTER in texts(spec, "footer")


def test_close_thresholds_get_separate_labels() -> None:
    spec = build_sun_chart(f.chart(survival=2.9, good_growth=3.0, months=f.months([30.0] * 12)))
    assert spec.problems() == []


@pytest.mark.parametrize("reason", list(UnavailableReason))
def test_not_available_card_for_every_reason(reason: UnavailableReason) -> None:
    spec = build_sun_chart(f.chart(unavailable=reason, months=(), growing_season_months=()))
    assert texts(spec, "not_available") == [theme.UNAVAILABLE_TEXT[reason]]
    assert not spec.of_role("bar") and not spec.of_role("bar_season")
    assert spec.problems() == []
    assert theme.ESTIMATE_FOOTER in texts(spec, "footer")


def test_the_no_location_text_is_the_contract_text() -> None:
    assert (
        theme.UNAVAILABLE_TEXT[UnavailableReason.no_location]
        == "Light not available: set your city in Settings"
    )
    assert (
        theme.UNAVAILABLE_TEXT[UnavailableReason.no_placement]
        == "Light not available: set where this plant stands"
    )
    assert (
        theme.UNAVAILABLE_TEXT[UnavailableReason.service_unavailable]
        == "Light not available right now"
    )
    assert theme.UNAVAILABLE_TEXT[UnavailableReason.computing] == "Light not computed yet"


# -- through the resolver and the fakes ---------------------------------------------------------


async def test_resolver_builds_the_chart_input_from_light_and_species(world: World) -> None:
    monstera = world.ids["monstera"]
    resolved = await world.render._resolver.sun_chart(monstera)
    data = resolved.data
    assert data.light_class is not None  # type: ignore[attr-defined]
    limits = world.light.thresholds(data.light_class)  # type: ignore[attr-defined]
    assert (data.survival, data.good_growth) == (limits.survival_min, limits.good_growth_min)  # type: ignore[attr-defined]
    profile = await world.light.monthly_profile(monstera)
    assert data.growing_season_months == tuple(sorted(profile.brightest_months))  # type: ignore[attr-defined]
    assert [m.dli_level for m in data.months] == [m.dli_level for m in profile.months]  # type: ignore[attr-defined]
    assert data.unavailable is None  # type: ignore[attr-defined]


async def test_medium_class_thresholds_are_one_and_three(world: World) -> None:
    limits = world.light.thresholds(LightClass.medium)
    assert (limits.survival_min, limits.good_growth_min) == (1.0, 3.0)


async def test_no_location_renders_the_not_available_card_and_raises_nothing(world: World) -> None:
    await world.clear_location()
    monstera = world.ids["monstera"]
    resolved = await world.render._resolver.sun_chart(monstera)
    assert resolved.data.unavailable is UnavailableReason.no_location  # type: ignore[attr-defined]
    result = await world.render.sun_chart(monstera)
    assert result.path.exists()
    assert isinstance(resolved.data, SunChartInput)
    spec = build_sun_chart(resolved.data)
    assert texts(spec, "not_available") == ["Light not available: set your city in Settings"]


async def test_a_plant_without_a_spot_says_so(world: World) -> None:
    room = await world.new_room(0.0, (("C", 1.0, 1.2),))
    pid = await world.new_plant(room, "Floaty", x_m=None, y_m=None)
    data = (await world.render._resolver.sun_chart(pid)).data
    assert isinstance(data, SunChartInput)
    spec = build_sun_chart(data)
    assert texts(spec, "not_available") == ["Light not available: set where this plant stands"]
