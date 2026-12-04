"""Phase 2 tests: hurricane track × polygon crossing.

Synthetic tracks use a 10°×10° square box(0, 0, 10, 10) in (lon, lat) and
fixes 6 hours apart unless stated.
"""
import numpy as np
import pandas as pd
import pytest
from shapely.geometry import Polygon, box

from src import config
from src.geometry import crossings, storm_crossing

T0 = pd.Timestamp("2000-09-01 00:00", tz="UTC")
SQUARE = box(0, 0, 10, 10)  # (minx=lon, miny=lat, maxx, maxy)


def track(points, storm_id="AL012000", name="TEST", hours=6.0):
    """points: list of (lon, lat, wind_kt[, status[, record_id]])."""
    rows = []
    for i, p in enumerate(points):
        lon, lat, wind = p[0], p[1], p[2]
        status = p[3] if len(p) > 3 else "HU"
        rid = p[4] if len(p) > 4 else ""
        rows.append(dict(
            storm_id=storm_id, name=name, year=2000,
            datetime=T0 + pd.Timedelta(hours=hours * i),
            record_id=rid, status=status, lon=float(lon), lat=float(lat),
            wind_kt=float(wind),
        ))
    return pd.DataFrame(rows)


class TestStormCrossing:
    def test_straight_track_through_box(self):
        r = storm_crossing(track([(-5, 5, 100), (5, 5, 100), (15, 5, 100)]), SQUARE)
        assert r["triggered_geometry"]
        assert r["max_wind_in_box"] == pytest.approx(100)

    def test_both_endpoints_outside_but_crossing(self):
        # only two fixes, both outside; the segment passes through the box
        r = storm_crossing(track([(-5, 5, 100), (15, 5, 60)]), SQUARE)
        assert r["triggered_geometry"]
        # enters at lon 0 → 25% along the segment → 1.5 h, wind 100 − 0.25·40 = 90
        assert r["entry_point"] == pytest.approx((0.0, 5.0))
        assert r["entry_time"] == T0 + pd.Timedelta(hours=1.5)
        assert r["max_wind_in_box"] == pytest.approx(90)

    def test_track_entirely_outside(self):
        r = storm_crossing(track([(-5, 20, 150), (15, 20, 150)]), SQUARE)
        assert not r["triggered_geometry"]
        assert np.isnan(r["max_wind_in_box"])

    def test_intensity_is_in_box_not_lifetime_max(self):
        # 150 kt far away, weakening to 100 before the box, 80 inside
        r = storm_crossing(track([(-20, 5, 150), (-5, 5, 100), (5, 5, 80)]), SQUARE)
        assert r["triggered_geometry"]
        # at entry (lon 0) the second segment is halfway: 100 − 0.5·20 = 90
        assert r["max_wind_in_box"] == pytest.approx(90)

    def test_strengthening_inside_box_uses_peak_inside(self):
        r = storm_crossing(track([(-5, 5, 80), (5, 5, 120), (15, 5, 60)]), SQUARE)
        assert r["max_wind_in_box"] == pytest.approx(120)
        assert r["max_wind_point"] == pytest.approx((5.0, 5.0))

    def test_fast_corner_clip_between_fixes(self):
        # clips the top-left corner for 1 of 6 hours — no fix is inside
        r = storm_crossing(track([(-1, 8.5, 100), (2, 11.5, 100)]), SQUARE)
        assert r["triggered_geometry"]
        assert r["entry_time"] == T0 + pd.Timedelta(hours=2)

    def test_tropical_only_excludes_extratropical_phase(self):
        # tropical until the midpoint between fixes (lon 0), extratropical inside
        t = track([(-5, 5, 100, "HU"), (5, 5, 100, "EX"), (15, 5, 100, "EX")])
        assert not storm_crossing(t, SQUARE, tropical_only=True)["triggered_geometry"]
        r = storm_crossing(t, SQUARE, tropical_only=False)
        assert r["triggered_geometry"]
        assert r["status_in_box"] == "EX"

    def test_tropical_only_keeps_tropical_half_of_transition_segment(self):
        # HU fix inside the box, EX fix outside: the HU half lies in the box
        t = track([(5, 5, 90, "HU"), (15, 5, 60, "EX")])
        r = storm_crossing(t, SQUARE, tropical_only=True)
        assert r["triggered_geometry"]
        assert r["max_wind_in_box"] == pytest.approx(90)
        assert r["status_in_box"] == "HU"

    def test_landfall_flag_inside_box(self):
        t = track([(-5, 5, 100), (5, 5, 100, "HU", "L"), (15, 5, 100)])
        assert storm_crossing(t, SQUARE)["landfall_in_box"]
        t2 = track([(-5, 5, 100, "HU", "L"), (15, 5, 100)])
        assert not storm_crossing(t2, SQUARE)["landfall_in_box"]

    def test_single_fix_storm(self):
        assert storm_crossing(track([(5, 5, 70)]), SQUARE)["triggered_geometry"]
        assert not storm_crossing(track([(50, 5, 70)]), SQUARE)["triggered_geometry"]

    def test_stationary_segment_inside(self):
        r = storm_crossing(track([(5, 5, 70), (5, 5, 90)]), SQUARE)
        assert r["triggered_geometry"]
        assert r["max_wind_in_box"] == pytest.approx(90)

    def test_lon_lat_order(self):
        # tall thin box: lon 0..1, lat 0..10
        tall = box(0, 0, 1, 10)
        # moves east along lat 5 → crosses
        assert storm_crossing(track([(-5, 5, 100), (5, 5, 100)]), tall)["triggered_geometry"]
        # moves north along lon 5 → misses (would hit if lon/lat were swapped)
        assert not storm_crossing(track([(5, -5, 100), (5, 5, 100)]), tall)["triggered_geometry"]

    def test_non_rectangular_polygon(self):
        tri = Polygon([(0, 0), (10, 0), (0, 10)])
        # passes the hypotenuse side, outside the triangle
        assert not storm_crossing(track([(6, 6, 100), (12, 12, 100)]), tri)["triggered_geometry"]
        assert storm_crossing(track([(-2, 2, 100), (4, 2, 100)]), tri)["triggered_geometry"]

    def test_missing_wind_is_ignored_not_fatal(self):
        r = storm_crossing(track([(-5, 5, np.nan), (5, 5, 80), (15, 5, np.nan)]), SQUARE)
        assert r["triggered_geometry"]
        assert r["max_wind_in_box"] == pytest.approx(80)


class TestCrossingsMany:
    def test_returns_only_crossing_storms(self):
        tracks = pd.concat([
            track([(-5, 5, 100), (15, 5, 100)], storm_id="AL012000", name="HIT"),
            track([(-5, 50, 100), (15, 50, 100)], storm_id="AL022000", name="MISS"),
            track([(-5, 5, 40, "EX"), (15, 5, 40, "EX")], storm_id="AL032000", name="EXTRA"),
        ])
        out = crossings(tracks, SQUARE)
        assert out["storm_id"].tolist() == ["AL012000"]
        out_all = crossings(tracks, SQUARE, tropical_only=False)
        assert sorted(out_all["storm_id"]) == ["AL012000", "AL032000"]

    def test_empty_result_has_columns(self):
        out = crossings(track([(-5, 50, 100), (15, 50, 100)]), SQUARE)
        assert len(out) == 0
        assert {"storm_id", "max_wind_in_box", "entry_time", "year"} <= set(out.columns)


# ---------------------------------------------------------------------------
# Real data
# ---------------------------------------------------------------------------
needs_data = pytest.mark.skipif(
    not config.HURDAT_ATL_PARQUET.exists(), reason="run `python scripts/build_data.py` first"
)


@pytest.fixture(scope="module")
def atl():
    return pd.read_parquet(config.HURDAT_ATL_PARQUET)


@needs_data
@pytest.mark.data
class TestRealCrossings:
    def test_ian_fort_myers_uses_in_box_wind(self, atl):
        # Box begins just east of Ian's 140 kt offshore fix (26.0N, 82.7W).
        fort_myers = box(-82.3, 26.3, -81.5, 27.0)
        ian = atl[atl.storm_id == "AL092022"]
        r = storm_crossing(ian, fort_myers)
        assert r["triggered_geometry"]
        assert 125 <= r["max_wind_in_box"] < 140
        assert r["landfall_in_box"]

    def test_andrew_in_south_florida_box(self, atl):
        r = storm_crossing(atl[atl.storm_id == "AL041992"], box(-81.0, 25.0, -79.8, 26.4))
        assert r["max_wind_in_box"] >= 137  # Cat 5 at Homestead


# ---------------------------------------------------------------------------
# Drawn shapes (GeoJSON from the map's draw tool; coordinates are [lon, lat])
# ---------------------------------------------------------------------------
from src.geometry import polygon_from_geojson  # noqa: E402


def _feature(ring):
    return {"type": "Feature", "properties": {}, "geometry": {"type": "Polygon", "coordinates": [ring]}}


class TestPolygonFromGeojson:
    def test_rectangle(self):
        ring = [[-81, 25], [-81, 26.4], [-79.8, 26.4], [-79.8, 25], [-81, 25]]
        p = polygon_from_geojson(_feature(ring))
        assert p.bounds == (-81, 25, -79.8, 26.4)  # (lon, lat) order preserved

    def test_accepts_bare_geometry(self):
        g = {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 0]]]}
        assert polygon_from_geojson(g).area == pytest.approx(0.5)

    def test_world_copy_longitudes_are_wrapped(self):
        # drawn one world-copy to the left: lon − 360
        ring = [[-441, 25], [-441, 26], [-440, 26], [-440, 25], [-441, 25]]
        assert polygon_from_geojson(_feature(ring)).bounds == (-81, 25, -80, 26)

    def test_self_intersecting_is_repaired(self):
        bowtie = [[0, 0], [2, 2], [2, 0], [0, 2], [0, 0]]
        p = polygon_from_geojson(_feature(bowtie))
        assert p.is_valid and p.area > 0

    @pytest.mark.parametrize("bad", [
        None, {}, {"type": "Feature", "geometry": {"type": "Point", "coordinates": [0, 0]}},
        _feature([[0, 0], [1, 1], [2, 2], [0, 0]]),  # zero area
    ])
    def test_rejects_unusable(self, bad):
        assert polygon_from_geojson(bad) is None


# ---------------------------------------------------------------------------
# Share-link encoding (Phase 5)
# ---------------------------------------------------------------------------
from src.geometry import polygon_from_param, polygon_to_param  # noqa: E402


class TestPolygonParam:
    def test_round_trip(self):
        p = Polygon([(-81.0, 25.0), (-79.8, 25.0), (-79.8, 26.4), (-81.0, 26.4)])
        text = polygon_to_param(p)
        assert text == "-81,25;-79.8,25;-79.8,26.4;-81,26.4"
        assert polygon_from_param(text).equals(p)

    def test_rounding(self):
        p = box(0.123456, 0, 1, 1)
        assert "0.123," in polygon_to_param(p)

    @pytest.mark.parametrize("bad", ["", "garbage", "1,2;3,4", "1,2,3;4,5;6,7", "0,0;1,1;2,2"])
    def test_malformed(self, bad):
        assert polygon_from_param(bad) is None


# ---------------------------------------------------------------------------
# Limits on user-supplied boxes (security review)
# ---------------------------------------------------------------------------
from src.geometry import box_size_problem  # noqa: E402


class TestBoxLimits:
    def test_presets_are_within_limits(self):
        from src.presets import PRESETS
        assert all(box_size_problem(p.polygon) is None for p in PRESETS.values())

    def test_too_large(self):
        assert "square degrees" in box_size_problem(box(-180, -60, 180, 60))
        assert box_size_problem(box(0, 0, 20, 20)) is None  # exactly at the limit

    def test_too_many_vertices(self):
        import math
        ring = [(math.cos(t) * 5, math.sin(t) * 5) for t in (i * 2 * math.pi / 150 for i in range(150))]
        assert "corners" in box_size_problem(Polygon(ring))

    def test_param_rejects_oversized_or_odd_input(self):
        many = ";".join(f"{i * 0.01},{(i % 2) * 0.01}" for i in range(500))
        assert polygon_from_param(many) is None                     # too many vertices / too long
        assert polygon_from_param("nan,0;1,0;1,1") is None           # non-finite
        assert polygon_from_param("0,0;1,0;1,95") is None            # latitude out of range
        assert polygon_from_param("0,0;1,0;1,1") is not None
