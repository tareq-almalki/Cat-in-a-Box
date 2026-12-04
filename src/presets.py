"""Example boxes so the app is useful immediately.

Coordinates are (lon, lat) rectangles, deliberately simple. They are
illustrative regions, not the boxes of any real transaction.
"""
from __future__ import annotations

from dataclasses import dataclass

from shapely.geometry import Polygon, box


@dataclass(frozen=True)
class Preset:
    key: str
    name: str
    peril: str                      # "hurricane" | "earthquake"
    bounds: tuple[float, float, float, float]  # (min_lon, min_lat, max_lon, max_lat)
    note: str = ""
    dataset: str = "hurdat"         # hurricanes: "hurdat" (Atlantic) | "ibtracs" (global)

    @property
    def polygon(self) -> Polygon:
        return box(*self.bounds)

    @property
    def coords(self) -> list[tuple[float, float]]:
        """Exterior ring as (lon, lat) tuples."""
        return list(self.polygon.exterior.coords)


PRESETS: dict[str, Preset] = {p.key: p for p in [
    Preset("miami", "Miami-Dade / South Florida", "hurricane", (-81.0, 25.0, -79.8, 26.4),
           "Miami-Dade and Broward plus adjacent coastal waters."),
    Preset("tampa", "Tampa Bay", "hurricane", (-83.2, 27.4, -82.2, 28.3)),
    Preset("houston", "Houston / Galveston", "hurricane", (-95.8, 28.9, -94.4, 30.1)),
    Preset("new_orleans", "New Orleans", "hurricane", (-90.8, 29.0, -89.2, 30.5),
           "Includes the Mississippi delta (Katrina's first Louisiana landfall at Buras)."),
    Preset("puerto_rico", "Puerto Rico", "hurricane", (-67.4, 17.8, -65.5, 18.6)),
    # Global tropical cyclones (IBTrACS, USA-agency 1-min winds)
    Preset("luzon", "Manila / Luzon", "hurricane", (119.5, 13.5, 122.5, 16.5), dataset="ibtracs"),
    Preset("hong_kong", "Hong Kong / Pearl River Delta", "hurricane", (112.5, 21.5, 115.0, 23.0),
           dataset="ibtracs"),
    Preset("queensland", "North Queensland (Townsville–Cairns)", "hurricane", (145.0, -20.0, 148.5, -16.0),
           dataset="ibtracs"),
    Preset("fiji", "Fiji", "hurricane", (176.5, -19.5, 181.8, -15.5), dataset="ibtracs",
           note="Spans the 180° meridian; longitudes past 180 are 'east of the date line'."),
    Preset("los_cabos", "Los Cabos / southern Baja", "hurricane", (-111.0, 22.5, -109.0, 24.5),
           dataset="ibtracs"),
    Preset("tokyo", "Tokyo region", "earthquake", (138.8, 34.8, 140.9, 36.3)),
    Preset("los_angeles", "Los Angeles", "earthquake", (-119.0, 33.5, -117.0, 34.6)),
    Preset("sf_bay", "San Francisco Bay Area", "earthquake", (-123.0, 37.2, -121.6, 38.3)),
    Preset("mexico_city", "Mexico City region", "earthquake", (-100.5, 17.5, -97.5, 20.0),
           "Inland region; the subduction-zone quakes that also shake the city lie further southwest."),
]}


def get_preset(key: str) -> Preset:
    return PRESETS[key]


def presets_for(peril: str, dataset: str | None = None) -> list[Preset]:
    return [p for p in PRESETS.values()
            if p.peril == peril and (dataset is None or p.dataset == dataset)]
