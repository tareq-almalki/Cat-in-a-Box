"""Phase 5 tests: IBTrACS parsing, and tracks/boxes across the antimeridian."""
import numpy as np
import pandas as pd
import pytest
from shapely.geometry import box

from src import config
from src.geometry import crossings, polygon_from_geojson, quake_crossings, storm_crossing
from src.ibtracs import parse_ibtracs
from src.quakes import QUAKE_COLUMNS

HEADER = ("SID,SEASON,NUMBER,BASIN,SUBBASIN,NAME,ISO_TIME,NATURE,LAT,LON,WMO_WIND,WMO_PRES,WMO_AGENCY,"
          "TRACK_TYPE,DIST2LAND,LANDFALL,IFLAG,USA_AGENCY,USA_ATCF_ID,USA_LAT,USA_LON,USA_RECORD,"
          "USA_STATUS,USA_WIND,USA_PRES")
UNITS = " ,Year, , , , , , ,degrees_north,degrees_east,kts,mb, , ,km,km, , , ,degrees_north,degrees_east, , ,kts,mb"


def row(sid, season, basin, name, t, nature, lat, lon, usa_wind, usa_status="", rec="", track="main", pres=""):
    return (f"{sid},{season},1,{basin},MM,{name},{t},{nature},{lat},{lon},,,,{track},100,100,O_____,"
            f",,,,{rec},{usa_status},{usa_wind},{pres}")


SNIPPET = "\n".join([
    HEADER, UNITS,
    # crosses the date line eastbound: lon 178 → 182 (IBTrACS keeps tracks continuous)
    row("2020001S15178", 2020, "SP", "TESTA", "2020-01-01 00:00:00", "TS", -17.0, 178.0, 90, "TY", pres="960"),
    row("2020001S15178", 2020, "SP", "TESTA", "2020-01-01 06:00:00", "TS", -17.0, 182.0, 100, "TY", "L"),
    row("2020001S15178", 2020, "SP", "TESTA", "2020-01-01 12:00:00", "ET", -18.0, 186.0, 60, "EX"),
    # no USA wind, older storm; MX nature with no USA status
    row("1950200N10130", 1950, "WP", "NOT_NAMED", "1950-07-19 00:00:00", "MX", 15.0, 130.0, " "),
    # Atlantic rows are skipped (HURDAT2 covers that basin)
    row("2020200N10300", 2020, "NA", "ATL", "2020-07-19 00:00:00", "TS", 15.0, -60.0, 50, "TS"),
    # spur tracks are skipped; provisional tracks are kept
    row("2026300N10130", 2026, "WP", "NEW", "2026-10-27 00:00:00", "TS", 12.0, 131.0, 45, "TS",
        track="PROVISIONAL"),
    row("2026300N10999", 2026, "WP", "SPUR", "2026-10-27 00:00:00", "TS", 12.0, 131.0, 45, "TS",
        track="US-PROVISIONAL_spur"),
]) + "\n"


@pytest.fixture(scope="module")
def ib():
    return parse_ibtracs(SNIPPET)


class TestParse:
    def test_schema_matches_hurdat(self, ib):
        for c in ["storm_id", "name", "year", "datetime", "record_id", "status", "lat", "lon",
                  "wind_kt", "pressure_mb", "basin"]:
            assert c in ib.columns

    def test_rows_kept_and_dropped(self, ib):
        assert sorted(ib.storm_id.unique()) == ["1950200N10130", "2020001S15178", "2026300N10130"]

    def test_values(self, ib):
        a = ib[ib.storm_id == "2020001S15178"].reset_index(drop=True)
        assert a.loc[1, "lon"] == 182.0          # continuous across 180, not wrapped
        assert a.loc[0, "wind_kt"] == 90
        assert a.loc[0, "pressure_mb"] == 960
        assert a.loc[1, "record_id"] == "L"
        assert a.loc[0, "datetime"] == pd.Timestamp("2020-01-01", tz="UTC")
        assert a.loc[0, "basin"] == "SP"
        assert a.loc[0, "name"] == "TESTA"

    def test_status_mapping(self, ib):
        a = ib[ib.storm_id == "2020001S15178"]
        assert a.status.tolist() == ["HU", "HU", "EX"]   # TY → HU (category comes from wind)
        old = ib[ib.storm_id == "1950200N10130"].iloc[0]
        assert old.status == "LO"                       # MX without a USA status → not tropical
        assert np.isnan(old.wind_kt)


# ---------------------------------------------------------------------------
# Antimeridian
# ---------------------------------------------------------------------------
T0 = pd.Timestamp("2020-01-01", tz="UTC")


def track(lons, lats, winds, sid="S1"):
    return pd.DataFrame(dict(
        storm_id=sid, name="X", year=2020,
        datetime=[T0 + pd.Timedelta(hours=6 * i) for i in range(len(lons))],
        record_id="", status="HU", lon=lons, lat=lats, wind_kt=winds,
    ))


FIJI_WEST = box(176, -19, 179.5, -16)    # entirely east-longitude
DATELINE = box(179, -19, 181, -16)       # spans 180 written past 180
DATELINE_NEG = box(-181, -19, -179, -16)  # same box, written past -180


class TestAntimeridian:
    def test_track_past_180_hits_box_written_negative(self):
        t = track([178, 182], [-17, -17], [100, 100])
        assert storm_crossing(t, DATELINE)["triggered_geometry"]
        assert len(crossings(t, DATELINE_NEG)) == 1

    def test_track_in_negative_lons_hits_box_past_180(self):
        # same storm expressed in −180..180
        t = track([-179.5, -178], [-17, -17], [100, 100])
        assert len(crossings(t, DATELINE)) == 1

    def test_no_false_hit_on_other_side_of_world(self):
        t = track([-2, 2], [-17, -17], [100, 100])
        assert len(crossings(t, DATELINE)) == 0
        assert len(crossings(t, FIJI_WEST)) == 0

    def test_quakes_either_side_of_180(self):
        q = pd.DataFrame([
            dict(id=i, time=T0, lon=lo, lat=-17.0, depth_km=10.0, mag=7.0, mag_type="mw", place="", url="")
            for i, lo in [("e", 179.8), ("w", -179.8), ("far", 170.0)]
        ], columns=QUAKE_COLUMNS)
        assert sorted(quake_crossings(q, DATELINE).id) == ["e", "w"]
        assert sorted(quake_crossings(q, DATELINE_NEG).id) == ["e", "w"]

    def test_drawn_box_across_dateline(self):
        ring = [[179, -19], [181, -19], [181, -16], [179, -16], [179, -19]]
        p = polygon_from_geojson({"type": "Polygon", "coordinates": [ring]})
        assert p.area == pytest.approx(6)
        t = track([178, 182], [-17, -17], [100, 100])
        assert len(crossings(t, p)) == 1


# ---------------------------------------------------------------------------
# Real data
# ---------------------------------------------------------------------------
needs = pytest.mark.skipif(not config.IBTRACS_PARQUET.exists(), reason="run scripts/build_data.py first")


@pytest.fixture(scope="module")
def g():
    return pd.read_parquet(config.IBTRACS_PARQUET)


@needs
@pytest.mark.data
class TestRealIbtracs:
    def test_basins_and_no_atlantic(self, g):
        assert set(g.basin.unique()) >= {"WP", "EP", "SP", "SI", "NI"}
        assert "NA" not in set(g.basin)

    def test_haiyan_2013(self, g):
        h = g[(g.name == "HAIYAN") & (g.year == 2013)]
        assert h.wind_kt.max() >= 165

    def test_winston_crosses_dateline_and_hits_fiji(self, g):
        from src.presets import get_preset

        w = g[(g.name == "WINSTON") & (g.year == 2016)]
        assert (w.lon > 180).any() or (w.lon < -170).any()
        r = storm_crossing(w, get_preset("fiji").polygon)
        assert r["triggered_geometry"] and r["max_wind_in_box"] >= 137
