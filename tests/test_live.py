"""Phase 4 tests: checking live events against saved boxes."""
import pandas as pd
from shapely.geometry import box

from src.live import SavedBox, check_live, default_saved_boxes
from src.quakes import QUAKE_COLUMNS


def feed(rows):
    """rows: (id, lon, lat, depth, mag)."""
    return pd.DataFrame([
        dict(id=i, time=pd.Timestamp("2026-12-01", tz="UTC"), lon=lo, lat=la, depth_km=d, mag=m,
             mag_type="mww", place=f"place {i}", url=f"https://x/{i}")
        for i, lo, la, d, m in rows
    ], columns=QUAKE_COLUMNS)


A = SavedBox("Box A", "earthquake", box(0, 0, 10, 10).wkt, tiers=((6.0, 0.5), (7.0, 1.0)), max_depth_km=100)
B = SavedBox("Box B", "earthquake", box(5, 5, 20, 20).wkt, tiers=((7.5, 1.0),), max_depth_km=None)
H = SavedBox("Hurricane box", "hurricane", box(0, 0, 50, 50).wkt, tiers=((96, 1.0),))


def test_flags():
    out = check_live(feed([
        ("trig", 2, 2, 30, 6.5),      # in A, meets tier 1
        ("below", 2, 2, 30, 5.0),     # in A, below trigger
        ("deep", 2, 2, 300, 7.2),     # in A by epicenter, too deep → below trigger
        ("both", 7, 7, 30, 7.8),      # in A and B, triggers both
        ("outside", 40, 40, 10, 7.9), # only in the hurricane box → ignored
    ]), [A, B, H]).set_index("id")
    assert out.loc["trig", "status"] == "triggers"
    assert out.loc["trig", "payout"] == 0.5
    assert out.loc["trig", "boxes"] == "Box A"
    assert out.loc["below", "status"] == "in box, below trigger"
    assert out.loc["deep", "status"] == "in box, below trigger"
    assert out.loc["both", "status"] == "triggers"
    assert out.loc["both", "boxes"] == "Box A, Box B"
    assert out.loc["both", "payout"] == 1.0
    assert out.loc["outside", "status"] == "outside saved boxes"
    assert out.loc["outside", "boxes"] == ""


def test_no_boxes_and_empty_feed():
    assert (check_live(feed([("x", 1, 1, 1, 6)]), [])["status"] == "outside saved boxes").all()
    assert len(check_live(feed([]), [A])) == 0


def test_default_boxes_are_quake_presets():
    boxes = default_saved_boxes()
    assert boxes and all(b.peril == "earthquake" for b in boxes)
    assert "Tokyo region" in {b.name for b in boxes}
