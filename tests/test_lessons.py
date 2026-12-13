"""Every lesson's settings must name real Explorer widgets and values the app offers."""
import pytest

from src import config
from src.lessons import LESSONS, LESSONS_BY_KEY
from src.presets import presets_for

OPTIONS = {
    "peril": {"Hurricane", "Earthquake"},
    "hu_data": {"Atlantic (HURDAT2)"},  # lessons stay on presets in the Atlantic data
    "box_Hurricane": {p.name for p in presets_for("hurricane", "hurdat")},
    "box_Earthquake": {p.name for p in presets_for("earthquake")},
    "mode_Hurricane": {"Simple (100%)", "Ladder"},
    "mode_Earthquake": {"Simple (100%)", "Ladder"},
    "min_cat": {1, 2, 3, 4, 5},
    "tropical_only": {True, False},
    "show_below": {True, False},
    "show_near": {True, False},
    "guess_first": {True, False},
}
RANGES = {"start_Hurricane": (1851, 2024), "start_Earthquake": (1900, 2024), "min_mag": (5.0, 9.5),
          "max_depth": (10, 700)}


def test_keys_unique():
    assert len(LESSONS_BY_KEY) == len(LESSONS)


@pytest.mark.parametrize("lesson", LESSONS, ids=lambda x: x.key)
def test_settings_are_valid(lesson):
    s = lesson.settings
    assert s["peril"] in OPTIONS["peril"]
    for key, value in s.items():
        if key in OPTIONS:
            assert value in OPTIONS[key], (key, value)
        else:
            lo, hi = RANGES[key]  # KeyError: a setting the app has no widget for
            assert lo <= value <= hi, (key, value)
    peril_keys = {k for k in s if k.endswith(("_Hurricane", "_Earthquake"))}
    assert all(k.endswith(s["peril"]) for k in peril_keys), "settings for the other peril"


@pytest.mark.parametrize("lesson", LESSONS, ids=lambda x: x.key)
def test_text_is_filled_in(lesson):
    for text in (lesson.title, lesson.summary, lesson.body, lesson.try_it, lesson.question, lesson.answer):
        assert text.strip()


def test_defaults_match_config():
    assert LESSONS_BY_KEY["earthquakes"].settings["min_mag"] == config.QUAKE_DEFAULT_MIN_MAG
