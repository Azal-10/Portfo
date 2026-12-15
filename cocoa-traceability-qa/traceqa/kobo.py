"""Lecture des champs géographiques exportés par KoboToolbox / ODK.

- geopoint : "lat lon altitude précision"
- geoshape : suite de geopoints séparés par ";" (le premier et le dernier doivent être identiques)
"""
from dataclasses import dataclass, field


@dataclass
class Geo:
    lat: float
    lon: float
    accuracy_m: float
    decimals: int


@dataclass
class Shape:
    points: list = field(default_factory=list)   # liste de Geo, dans l'ordre de relevé

    @property
    def is_closed(self):
        return len(self.points) > 1 and (self.points[0].lat, self.points[0].lon) == (self.points[-1].lat, self.points[-1].lon)

    @property
    def distinct_vertices(self):
        return len({(p.lat, p.lon) for p in self.points})

    def ring_lonlat(self, swap=False):
        """Anneau fermé en (lon, lat), prêt pour shapely."""
        ring = [(p.lat, p.lon) if swap else (p.lon, p.lat) for p in self.points]
        if ring and ring[0] != ring[-1]:
            ring.append(ring[0])
        return ring


def _decimals(token):
    return len(token.split(".")[1]) if "." in token else 0


def parse_geopoint(text):
    if not isinstance(text, str) or not text.strip():
        return None
    parts = text.split()
    if len(parts) < 2:
        raise ValueError(f"geopoint illisible : {text!r}")
    acc = float(parts[3]) if len(parts) > 3 else float("nan")
    return Geo(float(parts[0]), float(parts[1]), acc, min(_decimals(parts[0]), _decimals(parts[1])))


def parse_geoshape(text):
    if not isinstance(text, str) or not text.strip():
        return None
    return Shape([parse_geopoint(t) for t in text.split(";") if t.strip()])
