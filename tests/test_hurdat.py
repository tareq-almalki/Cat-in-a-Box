"""Phase 1 tests: HURDAT2 parser.

Two groups:
  * synthetic — a hand-written HURDAT2 snippet; always runs.
  * real data — the built parquet + raw file; skipped (not failed) if
    `python scripts/build_data.py` hasn't been run.
"""
import re

import numpy as np
import pandas as pd
import pytest

from src import config
from src.hurdat import (
    HurdatFormatError,
    parse_hurdat2,
    parse_lat,
    parse_lon,
    storm_summary,
)

# ---------------------------------------------------------------------------
# Synthetic snippet (format copied from the NHC spec; values made up).
# Storm 1: old-style 20-field data lines, -999 pressure, landfall record.
# Storm 2: 21-field lines (with radius of max wind), crosses 0° into the east.
# ---------------------------------------------------------------------------
SNIPPET = """\
AL011851,            UNNAMED,      3,
18510625, 0000,  , HU, 28.0N,  94.8W,  80, -999, -999, -999, -999, -999, -999, -999, -999, -999, -999, -999, -999, -999,
18510625, 0600,  , HU, 28.0N,  95.4W,  80, -999, -999, -999, -999, -999, -999, -999, -999, -999, -999, -999, -999, -999,
18510625, 1200, L, TS, 28.2N,  96.0W,   -99,  990, -999, -999, -999, -999, -999, -999, -999, -999, -999, -999, -999, -999,
AL132022,               TEST,      2,
20221001, 1800,  , EX, 45.5N,   1.5W,  45,  985,  120,  150,   60,   90,    0,    0,    0,    0,    0,    0,    0,    0,   40,
20221002, 0000,  , EX, 46.0N,   0.5E,  40,  988,  100,  140,   50,   80,    0,    0,    0,    0,    0,    0,    0,    0, -999,
"""

EXPECTED_COLUMNS = [
    "storm_id", "name", "year", "datetime", "record_id", "status",
    "lat", "lon", "wind_kt", "pressure_mb",
]


@pytest.fixture(scope="module")
def snip():
    return parse_hurdat2(SNIPPET)


class TestCoordinateParsing:
    def test_lat_north_positive(self):
        assert parse_lat("28.0N") == 28.0

    def test_lat_south_negative(self):
        assert parse_lat("12.5S") == -12.5

    def test_lon_west_negative(self):
        assert parse_lon("94.8W") == -94.8

    def test_lon_east_positive(self):
        assert parse_lon("0.5E") == 0.5

    def test_bad_hemisphere_raises(self):
        with pytest.raises(ValueError):
            parse_lon("94.8N")


class TestSyntheticSnippet:
    def test_schema(self, snip):
        assert list(snip.columns[: len(EXPECTED_COLUMNS)]) == EXPECTED_COLUMNS

    def test_row_and_storm_counts(self, snip):
        assert len(snip) == 5
        assert snip["storm_id"].nunique() == 2

    def test_fix_counts_match_header(self, snip):
        assert snip.groupby("storm_id").size().to_dict() == {"AL011851": 3, "AL132022": 2}

    def test_header_fields(self, snip):
        s = snip[snip.storm_id == "AL132022"].iloc[0]
        assert s["name"] == "TEST"
        assert s["year"] == 2022

    def test_datetime_utc(self, snip):
        t = snip.iloc[2]["datetime"]
        assert t == pd.Timestamp("1851-06-25 12:00", tz="UTC")

    def test_signed_lon(self, snip):
        assert snip.iloc[0]["lon"] == -94.8
        assert snip.iloc[-1]["lon"] == 0.5

    def test_record_id_and_status(self, snip):
        assert snip.iloc[2]["record_id"] == "L"
        assert snip.iloc[0]["record_id"] == ""
        assert snip.iloc[2]["status"] == "TS"

    def test_missing_values_become_nan(self, snip):
        assert np.isnan(snip.iloc[0]["pressure_mb"])
        assert np.isnan(snip.iloc[2]["wind_kt"])        # -99 legacy sentinel
        assert snip.iloc[2]["pressure_mb"] == 990
        assert snip.iloc[3]["rmw_nm"] == 40
        assert np.isnan(snip.iloc[4]["rmw_nm"])
        assert np.isnan(snip.iloc[0]["rmw_nm"])          # 20-field line: no RMW column

    def test_wind_radii_parsed(self, snip):
        assert snip.iloc[3]["r34_ne"] == 120
        assert snip.iloc[3]["r34_nw"] == 90

    def test_header_count_mismatch_raises(self):
        bad = SNIPPET.replace("UNNAMED,      3,", "UNNAMED,      4,")
        with pytest.raises(HurdatFormatError):
            parse_hurdat2(bad)

    def test_storm_summary_bbox(self, snip):
        summ = storm_summary(snip).set_index("storm_id")
        a = summ.loc["AL011851"]
        assert (a.min_lon, a.max_lon, a.min_lat, a.max_lat) == (-96.0, -94.8, 28.0, 28.2)
        assert a.n_fixes == 3
        assert a.max_wind_kt == 80
        assert bool(a.has_landfall) is True


# ---------------------------------------------------------------------------
# Real data
# ---------------------------------------------------------------------------
HEADER_RE = re.compile(r"^(AL\d{6}),\s*([^,]*),\s*(\d+),\s*$")


def _raw_path():
    return config.RAW_DIR / config.HURDAT_ATL_FILE


needs_data = pytest.mark.skipif(
    not (config.HURDAT_ATL_PARQUET.exists() and _raw_path().exists()),
    reason="run `python scripts/build_data.py` first",
)


@pytest.fixture(scope="module")
def atl():
    return pd.read_parquet(config.HURDAT_ATL_PARQUET)


@pytest.fixture(scope="module")
def raw_headers():
    """Header lines counted straight from the raw text, independent of the parser."""
    out = {}
    with open(_raw_path(), encoding="utf-8") as f:
        for line in f:
            m = HEADER_RE.match(line.strip())
            if m:
                out[m.group(1)] = int(m.group(3))
    return out


@needs_data
@pytest.mark.data
class TestRealAtlantic:
    def test_storm_count_matches_header_lines(self, atl, raw_headers):
        assert len(raw_headers) > 1900
        assert atl["storm_id"].nunique() == len(raw_headers)

    def test_fix_counts_match_headers(self, atl, raw_headers):
        counts = atl.groupby("storm_id").size().to_dict()
        assert counts == raw_headers

    def test_andrew_1992(self, atl):
        andrew = atl[atl.storm_id == "AL041992"]
        assert (andrew["name"] == "ANDREW").all()
        assert andrew["wind_kt"].max() >= 145

    def test_katrina_2005(self, atl):
        k = atl[atl.storm_id == "AL122005"]
        assert len(k) > 0 and (k["name"] == "KATRINA").all()

    def test_ian_2022_landfall(self, atl):
        ian = atl[atl.storm_id == "AL092022"]
        assert (ian["name"] == "IAN").all()
        assert (ian["record_id"] == "L").any()

    def test_longitude_signs_match_raw_hemisphere(self, atl):
        # Every 'W' in the raw file must be <= 0 (the file has some "0.0W"),
        # every 'E' >= 0. Rows are aligned on (storm_id, datetime), not on
        # file order, because the parquet is sorted by storm_id.
        recs, sid = [], None
        with open(_raw_path(), encoding="utf-8") as f:
            for line in f:
                m = HEADER_RE.match(line.strip())
                if m:
                    sid = m.group(1)
                elif line.strip():
                    p = [x.strip() for x in line.split(",")]
                    recs.append((sid, p[0] + p[1].zfill(4), p[5][-1], float(p[5][:-1])))
        raw = pd.DataFrame(recs, columns=["storm_id", "key", "hemi", "abs_lon"])
        ours = atl.assign(key=atl["datetime"].dt.strftime("%Y%m%d%H%M"))[["storm_id", "key", "lon"]]
        ours = ours.astype({"storm_id": object})
        m = raw.merge(ours, on=["storm_id", "key"], how="outer", validate="1:1", indicator=True)
        assert (m["_merge"] == "both").all()
        assert (m.loc[m.hemi == "W", "lon"] <= 0).all()
        assert (m.loc[m.hemi == "E", "lon"] >= 0).all()
        assert np.allclose(m["lon"].abs(), m["abs_lon"])
        # sanity: the basin is overwhelmingly western hemisphere
        assert (atl["lon"] < 0).mean() > 0.99

    def test_no_sentinels_left(self, atl):
        # lat/lon excluded: -99 to -100 is a legitimate longitude.
        cols = [c for c in atl.select_dtypes("number").columns if c not in ("lat", "lon", "year")]
        assert "wind_kt" in cols and "pressure_mb" in cols
        assert not (atl[cols] < 0).any().any()

    def test_datetime_is_utc_and_sorted(self, atl):
        assert str(atl["datetime"].dt.tz) == "UTC"
        assert atl.groupby("storm_id")["datetime"].apply(lambda s: s.is_monotonic_increasing).all()

    def test_storms_table(self, atl):
        storms = pd.read_parquet(config.HURDAT_ATL_STORMS_PARQUET)
        assert len(storms) == atl["storm_id"].nunique()
        assert (storms.min_lon <= storms.max_lon).all()
