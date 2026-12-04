"""Phase 4 tests: USGS ComCat parsing, time chunking, earthquake triggers."""
import pandas as pd
import pytest
from shapely.geometry import box

from src import config
from src.geometry import quake_crossings
from src.quakes import QUAKE_COLUMNS, parse_comcat_csv, parse_feed_geojson, plan_chunks
from src.triggers import Ladder, apply_quake_trigger, simple_ladder

CSV = """\
time,latitude,longitude,depth,mag,magType,nst,gap,dmin,rms,net,id,updated,place,type,horizontalError,depthError,magError,magNst,status,locationSource,magSource
2011-03-11T05:46:24.120Z,38.297,142.373,29,9.1,mww,541,9.5,,1.16,official,official20110311054624120_30,2023-09-22T21:37:03.392Z,"2011 Great Tohoku Earthquake, Japan",earthquake,,,,,reviewed,official,official
1923-09-01T02:58:35.770Z,35.405,139.084,15,7.9,mw,,,,,iscgem,iscgem911526,2022-04-25T00:00:00.000Z,"Kanto, Japan",earthquake,,,,,reviewed,iscgem,iscgem
2020-01-01T00:00:00.000Z,10.0,-170.5,600.5,5.2,mb,,,,,us,us0000test,2020-01-02T00:00:00.000Z,,earthquake,,,,,reviewed,us,us
"""

FEED = {
    "type": "FeatureCollection",
    "metadata": {"generated": 1764800000000, "title": "USGS M4.5+ Earthquakes, Past Week", "count": 2},
    "features": [
        {"type": "Feature", "id": "us7000abcd",
         "properties": {"mag": 6.1, "place": "50 km E of Somewhere, Japan", "time": 1764790000000,
                        "url": "https://earthquake.usgs.gov/earthquakes/eventpage/us7000abcd",
                        "magType": "mww", "type": "earthquake"},
         "geometry": {"type": "Point", "coordinates": [140.0, 35.5, 40.2]}},
        {"type": "Feature", "id": "us7000efgh",
         "properties": {"mag": None, "place": None, "time": 1764780000000, "url": "u", "magType": None,
                        "type": "quarry blast"},
         "geometry": {"type": "Point", "coordinates": [-100.0, 20.0, 1.0]}},
    ],
}


class TestParsing:
    def test_csv_schema_and_values(self):
        df = parse_comcat_csv(CSV)
        assert list(df.columns) == QUAKE_COLUMNS
        assert len(df) == 3
        tohoku = df.iloc[0]
        assert tohoku["mag"] == 9.1 and tohoku["depth_km"] == 29
        assert (tohoku["lon"], tohoku["lat"]) == (142.373, 38.297)  # (lon, lat)
        assert tohoku["time"] == pd.Timestamp("2011-03-11 05:46:24.120", tz="UTC")
        assert tohoku["url"].endswith("/eventpage/official20110311054624120_30")
        assert df.iloc[2]["place"] == ""  # missing place → empty string
        assert df.iloc[1]["mag_type"] == "mw"

    def test_feed_geojson(self):
        df = parse_feed_geojson(FEED)
        assert list(df.columns) == QUAKE_COLUMNS
        assert df["id"].tolist() == ["us7000abcd"]  # non-earthquakes dropped
        r = df.iloc[0]
        assert (r["lon"], r["lat"], r["depth_km"]) == (140.0, 35.5, 40.2)
        assert r["time"] == pd.Timestamp(1764790000000, unit="ms", tz="UTC")

    def test_feed_empty(self):
        df = parse_feed_geojson({"type": "FeatureCollection", "features": []})
        assert len(df) == 0 and list(df.columns) == QUAKE_COLUMNS


class TestChunking:
    def test_splits_until_under_limit(self):
        # fake catalog: 1 event per day, limit 100 → every chunk ≤ 100 days
        def count(start, end):
            return (end - start).days

        chunks = plan_chunks(count, pd.Timestamp("2000-01-01"), pd.Timestamp("2002-01-01"), limit=100)
        assert all(count(a, b) <= 100 for a, b in chunks)
        assert chunks[0][0] == pd.Timestamp("2000-01-01")
        assert chunks[-1][1] == pd.Timestamp("2002-01-01")
        assert all(chunks[i][1] == chunks[i + 1][0] for i in range(len(chunks) - 1))  # contiguous

    def test_no_split_when_small(self):
        chunks = plan_chunks(lambda a, b: 5, pd.Timestamp("1900-01-01"), pd.Timestamp("2000-01-01"), limit=100)
        assert len(chunks) == 1


def quakes(rows):
    """rows: (id, lon, lat, depth, mag, year)."""
    return pd.DataFrame([
        dict(id=i, time=pd.Timestamp(f"{y}-06-01", tz="UTC"), lon=lo, lat=la, depth_km=d, mag=m,
             mag_type="mw", place=f"place {i}", url=f"https://x/{i}")
        for i, lo, la, d, m, y in rows
    ], columns=QUAKE_COLUMNS)


SQ = box(0, 0, 10, 10)


class TestQuakeTrigger:
    def test_epicenter_and_depth(self):
        q = quakes([
            ("in", 5, 5, 30, 7.5, 2000),
            ("deep", 5, 5, 300, 7.5, 2000),
            ("out", 15, 5, 30, 7.5, 2000),
            ("edge", 10, 5, 30, 7.5, 2000),  # on the boundary counts
            ("swapped", 5, 15, 30, 7.5, 2000),  # (lon=5, lat=15) is outside
        ])
        hits = quake_crossings(q, SQ, max_depth_km=100)
        assert sorted(hits["id"]) == ["edge", "in"]
        assert sorted(quake_crossings(q, SQ, max_depth_km=None)["id"]) == ["deep", "edge", "in"]

    def test_ladder_by_magnitude(self):
        q = quakes([("a", 5, 5, 10, 6.9, 2000), ("b", 5, 5, 10, 7.0, 2001), ("c", 5, 5, 10, 8.2, 2002)])
        ev = apply_quake_trigger(q, Ladder([(7.0, 0.5), (8.0, 1.0)]))
        assert ev["event_id"].tolist() == ["b", "c"]
        assert ev["payout"].tolist() == [0.5, 1.0]
        assert ev["intensity"].tolist() == [7.0, 8.2]
        assert ev["year"].tolist() == [2001, 2002]
        assert {"event_id", "name", "date", "year", "intensity", "payout", "depth_km", "url"} <= set(ev.columns)

    def test_empty(self):
        ev = apply_quake_trigger(quakes([]), simple_ladder(7.0))
        assert len(ev) == 0 and "payout" in ev.columns


# ---------------------------------------------------------------------------
# Real catalog
# ---------------------------------------------------------------------------
needs_catalog = pytest.mark.skipif(
    not config.QUAKES_PARQUET.exists(), reason="run `python scripts/build_data.py` first"
)


@pytest.fixture(scope="module")
def cat():
    return pd.read_parquet(config.QUAKES_PARQUET)


@needs_catalog
@pytest.mark.data
class TestRealCatalog:
    def test_sanity(self, cat):
        assert len(cat) > 50_000
        assert cat["id"].is_unique
        assert cat["mag"].min() >= config.QUAKE_MIN_MAG
        assert cat["lon"].between(-180, 180).all() and cat["lat"].between(-90, 90).all()
        assert str(cat["time"].dt.tz) == "UTC"
        assert cat["time"].min().year <= 1901

    def test_tohoku_2011(self, cat):
        big = cat[(cat.time.dt.year == 2011) & (cat.mag >= 9.0)]
        assert len(big) == 1
        assert 141 < big.iloc[0]["lon"] < 144

    def test_tokyo_preset_m7_includes_kanto_1923(self, cat):
        from src.presets import get_preset

        hits = quake_crossings(cat, get_preset("tokyo").polygon, max_depth_km=100)
        ev = apply_quake_trigger(hits, simple_ladder(7.0))
        assert (ev["date"].dt.year == 1923).any()
        assert len(ev) >= 2  # Kanto + its next-day M7.85 aftershock
