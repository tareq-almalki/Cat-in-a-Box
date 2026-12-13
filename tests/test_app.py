"""App smoke tests: the Streamlit app runs headless without errors.

The map component doesn't render under AppTest (it returns no drawings), so
these cover presets, controls, metrics, saved boxes and the Live tab (with the
USGS feed replaced by a fixture), not drawing.
"""
import json

import pandas as pd
import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from src import config
from src import quakes as qk
from src.glossary import GLOSSARY
from src.lessons import LESSONS

pytestmark = [
    pytest.mark.data,
    pytest.mark.skipif(not (config.HURDAT_ATL_PARQUET.exists() and config.QUAKES_PARQUET.exists()),
                       reason="run scripts/build_data.py first"),
]

APP = str(config.ROOT / "app.py")


def run(*steps):
    at = AppTest.from_file(APP, default_timeout=90)
    at.run()
    for fn in steps:
        fn(at)
        at.run()
    assert not at.exception, at.exception
    return at


def metric(at, label):
    return next(m for m in at.metric if m.label == label).value


def peril(name):
    return lambda a: a.button_group(key="peril").set_value(name)


# --- hurricanes -------------------------------------------------------------------
def test_default_miami_cat3():
    at = run()
    assert at.selectbox(key="box_Hurricane").value == "Miami-Dade / South Florida"
    assert metric(at, "Triggering events") == "13"
    assert metric(at, "Expected loss") == "9.5%"
    assert len(at.dataframe) == 3  # events + near misses + sensitivity


def test_change_category_and_start_year():
    at = run(lambda a: a.select_slider(key="min_cat").set_value(5),
             lambda a: a.slider(key="start_Hurricane").set_value(1950))
    assert metric(at, "Triggering events") == "1"  # Andrew


def test_ladder_mode():
    at = run(lambda a: a.button_group(key="mode_Hurricane").set_value("Ladder"))
    assert metric(at, "Triggering events") == "13"
    el = float(metric(at, "Expected loss").rstrip("%"))
    assert 0 < el < 9.5  # partial payouts lower EL


def test_custom_without_drawing_prompts():
    at = run(lambda a: a.selectbox(key="box_Hurricane").set_value("Custom — draw on map"))
    assert any("Draw a box" in h.value for h in at.subheader)


# --- earthquakes ------------------------------------------------------------------
def test_tokyo_m7_hits():
    at = run(peril("Earthquake"))
    assert at.selectbox(key="box_Earthquake").value == "Tokyo region"
    n = int(metric(at, "Triggering events"))
    assert n >= 2  # 1923 Kanto (M7.96) and its M7.85 aftershock the next day
    places = " ".join(at.dataframe[0].value["Date (UTC)"])
    assert "1923-09-01" in places  # Great Kanto earthquake


def test_quake_depth_and_magnitude_controls():
    shallow = run(peril("Earthquake"), lambda a: a.slider(key="max_depth").set_value(10))
    deep = run(peril("Earthquake"), lambda a: a.slider(key="max_depth").set_value(700))
    assert int(metric(shallow, "Triggering events")) <= int(metric(deep, "Triggering events"))
    m6 = run(peril("Earthquake"), lambda a: a.slider(key="min_mag").set_value(6.0))
    assert int(metric(m6, "Triggering events")) > int(metric(deep, "Triggering events")) - 1


# --- saved boxes + live tab ---------------------------------------------------------
FAKE_FEED = pd.DataFrame([
    dict(id="t1", time=pd.Timestamp("2026-12-03 10:00", tz="UTC"), lon=139.8, lat=35.6, depth_km=40.0,
         mag=7.3, mag_type="mww", place="near Tokyo", url="https://example.org/t1"),
    dict(id="b1", time=pd.Timestamp("2026-12-03 11:00", tz="UTC"), lon=139.8, lat=35.6, depth_km=40.0,
         mag=5.1, mag_type="mb", place="also near Tokyo", url="https://example.org/b1"),
    dict(id="o1", time=pd.Timestamp("2026-12-03 12:00", tz="UTC"), lon=-70.0, lat=-30.0, depth_km=30.0,
         mag=6.5, mag_type="mww", place="Chile", url="https://example.org/o1"),
], columns=qk.QUAKE_COLUMNS)


@pytest.fixture
def fake_feed(monkeypatch):
    monkeypatch.setattr(qk, "fetch_feed", lambda level, period: (FAKE_FEED.copy(), None))
    st.cache_data.clear()
    yield
    st.cache_data.clear()


def open_live(a):
    a.session_state["tab"] = "Live Quakes"


def test_live_tab_flags_events(fake_feed):
    at = run(open_live)
    assert metric(at, "Events in feed") == "3"
    assert metric(at, "Would trigger a saved box") == "1"   # t1 in the Tokyo example box
    assert metric(at, "In a saved box, below trigger") == "1"
    events = at.dataframe[0].value
    assert events.iloc[0]["Status"] == "triggers"
    assert events.iloc[0]["Saved boxes"] == "Tokyo region"


def test_saving_a_box_adds_it_to_live_check(fake_feed):
    # Save Tokyo with an M5+ trigger, then the M5.1 event triggers too.
    at = run(peril("Earthquake"),
             lambda a: a.slider(key="min_mag").set_value(5.0),
             lambda a: a.text_input(key="save_name::Earthquake::Tokyo region").set_value("Tokyo M5"),
             lambda a: next(b for b in a.button if b.label == "Save box").click(),
             open_live)
    assert "Tokyo M5" in {b.name for b in at.session_state["saved_boxes"]}
    assert metric(at, "Would trigger a saved box") == "2"


def test_live_feed_error_is_shown(monkeypatch):
    def boom(level, period):
        raise ConnectionError("offline")
    monkeypatch.setattr(qk, "fetch_feed", boom)
    st.cache_data.clear()
    at = run(open_live)
    assert any("offline" in e.value for e in at.error)
    st.cache_data.clear()


# --- Phase 5: global cyclones, charts, share links -----------------------------------
needs_ibtracs = pytest.mark.skipif(not config.IBTRACS_PARQUET.exists(), reason="run scripts/build_data.py first")


@needs_ibtracs
def test_global_dataset_fiji_across_dateline():
    at = run(lambda a: a.button_group(key="hu_data").set_value("Global (IBTrACS)"),
             lambda a: a.selectbox(key="box_Hurricane_global").set_value("Fiji"),
             lambda a: a.select_slider(key="min_cat").set_value(5))
    assert int(metric(at, "Triggering events")) >= 1
    assert "Winston" in set(at.dataframe[0].value["Storm"])
    assert "NHC report" not in at.dataframe[0].value.columns


def test_charts_render():
    at = run()
    assert len(at.echarts_chart) == 2  # payout timeline + sensitivity


def test_shared_link_restores_settings():
    at = AppTest.from_file(APP, default_timeout=90)
    at.query_params["peril"] = "Earthquake"
    at.query_params["box_Earthquake"] = "Custom — draw on map"
    at.query_params["poly"] = "138.8,34.8;140.9,34.8;140.9,36.3;138.8,36.3"  # = the Tokyo preset
    at.query_params["min_mag"] = "7.5"
    at.run()
    assert not at.exception, at.exception
    assert at.slider(key="min_mag").value == 7.5
    assert any(h.value == "Custom box" for h in at.subheader)
    assert metric(at, "Triggering events") == "2"  # Kanto M7.96 + M7.85 aftershock


def test_shared_link_restores_ladder():
    at = AppTest.from_file(APP, default_timeout=90)
    at.query_params["mode_Hurricane"] = "Ladder"
    at.query_params["lad_hu"] = "4:40,5:100"
    at.run()
    assert not at.exception, at.exception
    ed = at.data_editor(key="ladder_hu").value
    assert ed["Category"].tolist() == [4, 5] and ed["Payout %"].tolist() == [40, 100]


def test_oversized_shared_box_is_refused():
    at = AppTest.from_file(APP, default_timeout=90)
    at.query_params["box_Hurricane"] = "Custom — draw on map"
    at.query_params["poly"] = "-100,0;-40,0;-40,50;-100,50"  # 60° × 50°
    at.run()
    assert not at.exception, at.exception
    assert any("Box too large" in (w.proto.title or "") or "square degrees" in w.value for w in at.warning)
    assert not any(m.label == "Triggering events" for m in at.metric)  # no analysis ran


def test_oversized_ladder_param_is_ignored():
    at = AppTest.from_file(APP, default_timeout=90)
    at.query_params["mode_Hurricane"] = "Ladder"
    at.query_params["lad_hu"] = ",".join(f"{c}:{c * 5}" for c in range(1, 30))
    at.run()
    assert not at.exception, at.exception
    assert at.data_editor(key="ladder_hu").value["Category"].tolist() == [3, 4, 5]  # fell back to default


def test_shared_link_restores_quake_ladder():
    at = AppTest.from_file(APP, default_timeout=90)
    at.query_params["peril"] = "Earthquake"
    at.query_params["mode_Earthquake"] = "Ladder"
    at.query_params["lad_eq"] = "7:50,7.9:100"
    at.run()
    assert not at.exception, at.exception
    assert at.data_editor(key="ladder_eq").value["Magnitude"].tolist() == [7.0, 7.9]
    assert metric(at, "Triggering events") == "2"           # Kanto pair, both ≥ M7
    assert metric(at, "Expected loss") == "0.8%"           # 1923: 100% + 50%, capped at 100%, over 125 years


def test_bad_category_in_shared_ladder_shows_error():
    at = AppTest.from_file(APP, default_timeout=90)
    at.query_params["mode_Hurricane"] = "Ladder"
    at.query_params["lad_hu"] = "7:100"
    at.run()
    assert not at.exception, at.exception
    assert any("Ladder" in e.value for e in at.error)


# --- Learn tab and "Show the math" ------------------------------------------------------
def test_show_the_math_popovers():
    at = run()
    assert sum(p.proto.popover.label == "Show the math" for p in at.get("popover")) == 5
    assert any(r"\frac{13}{" in m.value for m in at.markdown)  # Miami: 13 events over T years


def test_learn_tab_lists_lessons():
    at = run(lambda a: a.session_state.__setitem__("tab", "Learn"))
    assert len(at.expander) == len(LESSONS)


def test_lesson_opens_explorer_with_its_settings():
    at = run(lambda a: a.session_state.__setitem__("tab", "Learn"),
             lambda a: a.button(key="open_earthquakes").click())
    assert at.session_state["tab"] == "Trigger Explorer"
    assert at.button_group(key="peril").value == "Earthquake"
    assert at.selectbox(key="box_Earthquake").value == "Tokyo region"
    assert int(metric(at, "Triggering events")) >= 2
    assert any("Lesson: Earthquake triggers" in m.value for m in at.markdown)
    at.button(key="banner_close").click().run()
    assert not any("Lesson:" in m.value for m in at.markdown)


def test_lesson_changes_start_year():
    at = run(lambda a: a.session_state.__setitem__("tab", "Learn"),
             lambda a: a.button(key="open_uncertainty").click())
    assert at.slider(key="start_Hurricane").value == 1966


def test_near_misses_table_and_toggle():
    at = run()
    near = at.dataframe[1].value
    assert "Donna" in set(near["Event"])  # 1960: Cat 4 passed just outside the Miami box
    assert set(near["Why it didn't pay"]) <= {"Outside the box", "Just below"}
    off = run(lambda a: a.toggle(key="show_near").set_value(False))
    assert len(off.dataframe) == 2


def test_quake_near_misses_include_too_deep():
    at = run(peril("Earthquake"), lambda a: a.slider(key="max_depth").set_value(10))
    near = next(d.value for d in at.dataframe if "Why it didn't pay" in d.value.columns)
    kinds = set(near["Why it didn't pay"])
    assert "Too deep" in kinds


def test_guess_first_hides_then_reveals():
    at = run(lambda a: a.toggle(key="guess_first").set_value(True))
    assert not any(m.label == "Triggering events" for m in at.metric)
    assert len(at.dataframe) == 0
    at.select_slider(key="guess_choice").set_value("1 in 10 years").run()
    next(b for b in at.button if b.label == "Reveal").click().run()
    assert not at.exception, at.exception
    assert metric(at, "Triggering events") == "13"
    assert any("Inside the range" in (s.proto.title or "") for s in at.success)
    at.select_slider(key="min_cat").set_value(5).run()  # a new trigger asks for a new guess
    assert not any(m.label == "Triggering events" for m in at.metric)


def test_frequency_lesson_turns_on_guess_first():
    at = run(lambda a: a.session_state.__setitem__("tab", "Learn"),
             lambda a: a.button(key="open_frequency").click())
    assert at.toggle(key="guess_first").value is True


def test_challenge_checklist_updates():
    at = run(lambda a: a.session_state.__setitem__("tab", "Learn"),
             lambda a: a.button(key="start_pr_ten").click())
    assert at.selectbox(key="box_Hurricane").value == "Puerto Rico"
    assert any("Challenge: A 1-in-10-year cover" in m.value for m in at.markdown)
    assert not any("Challenge met" in (s.proto.title or "") for s in at.success)
    at.select_slider(key="min_cat").set_value(1).run()
    assert any("Challenge met" in (s.proto.title or "") for s in at.success)
    assert "pr_ten" in at.session_state["challenges_done"]


def test_glossary_search():
    at = run(lambda a: a.session_state.__setitem__("tab", "Learn"))
    assert len(at.table[0].value) == len(GLOSSARY)
    at.text_input(key="glossary_query").set_value("basis").run()
    assert "Basis risk" in at.table[0].value.index
    assert len(at.table[0].value) < len(GLOSSARY)


def click_replay(at, row):
    """Press a row's Replay button. AppTest can't click a ButtonColumn, so send the click the browser would send
    (a one-run string trigger) through AppTest's private runner."""
    df = at.dataframe[0]
    states = at._tree.get_widget_states()
    ws = states.widgets.add()
    ws.id = df.proto.button_click_widgets["Replay"]
    ws.string_trigger_value.data = json.dumps({"row": row, "label": "Replay"})
    at._run(states)
    assert not at.exception, at.exception


def dialog_titles(at):
    return [m.value for m in at.markdown if m.value.startswith("### ")]


def test_storm_replay_dialog():
    at = run()
    storm = at.dataframe[0].value.iloc[0]
    click_replay(at, 0)
    assert dialog_titles(at) == [f"### {storm['Storm']} {storm['Date (UTC)'][:4]}"]
    assert {"Wind", "Centre in the box", "Trigger"} <= {m.label for m in at.metric}
    step = at.select_slider(key="replay_step")
    step.set_value(step.options[-1]).run()  # moving the slider reruns only the dialog
    assert not at.exception, at.exception
    assert metric(at, "Trigger") == "reached" and dialog_titles(at)
    at.run()  # the click is a one-run trigger: an unrelated rerun doesn't reopen the dialog
    assert not dialog_titles(at) and "Wind" not in {m.label for m in at.metric}
