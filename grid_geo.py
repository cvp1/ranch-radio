"""Maidenhead grid geometry: the roster's distance and bearing, and the
Rose tab's sectors and rings, shared by its two layers: worked (logsync_rose,
from the logbook) and heard (rose_heard, from PSKReporter). Stdlib only, and
imports nothing of the station's, so the heard layer doesn't pull in the
logbook sync.

    latlon(g)          the centre of a 4- or 6-character grid, (lat, lon)
    distance_bearing(a, b)  (km, degrees) great circle, or (None, None)
    sector(bearing)    0..15, the 16 compass points, N centred on 0
    ring(km)           0..len(RING_EDGES), the distance ring
    grid(g)            a 4- or 6-character grid, else ""
    place(a, b)        (sector, ring, km) from grid a to grid b, or None

Sectors are 22.5 degrees wide and centred on their point (N is 348.75 to
11.25). Rings follow how HF gets there, not round numbers: under 1,000 km
(short skip, regional), one F2 hop (to 4,000), two hops (to 8,000), long haul
(to 13,000), and beyond (toward the antipode, ~20,000). AA00 (AA00AA) is no
grid: some loggers write it for "unknown", and it would put the station at
the South Pole (a JA logged with AA00AA drew due south, 2026-12-16).
"""
import bisect
import math
import re

SECTORS = 16
POINTS = ("N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW")
RING_EDGES = (1000, 4000, 8000, 13000)    # km; ring i ends at RING_EDGES[i], the last is open
_GRID = re.compile(r"[A-Ra-r]{2}[0-9]{2}([A-Xa-x]{2})?")


def latlon(grid):
    """The centre of a 4- or 6-character Maidenhead grid, (lat, lon), or None."""
    g = (grid or "").strip()
    if not re.fullmatch(r"[A-Ra-r]{2}[0-9]{2}([A-Xa-x]{2})?", g):
        return None
    g = g[:2].upper() + g[2:4] + g[4:].lower()
    lon = (ord(g[0]) - 65) * 20 - 180 + int(g[2]) * 2
    lat = (ord(g[1]) - 65) * 10 - 90 + int(g[3])
    if len(g) == 6:
        lon += (ord(g[4]) - 97) * (2 / 24) + (1 / 24)
        lat += (ord(g[5]) - 97) * (1 / 24) + (1 / 48)
    else:
        lon, lat = lon + 1, lat + 0.5
    return lat, lon


def distance_bearing(a, b):
    """(km, degrees) from grid a to grid b, or (None, None)."""
    p, q = latlon(a), latlon(b)
    if not p or not q:
        return None, None
    la1, lo1, la2, lo2 = map(math.radians, (*p, *q))
    d = 2 * 6371 * math.asin(math.sqrt(math.sin((la2 - la1) / 2) ** 2
                                       + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2))
    y = math.sin(lo2 - lo1) * math.cos(la2)
    x = math.cos(la1) * math.sin(la2) - math.sin(la1) * math.cos(la2) * math.cos(lo2 - lo1)
    return round(d), round((math.degrees(math.atan2(y, x)) + 360) % 360)


def sector(bearing):
    """0..15 for a bearing in degrees, N centred on 0."""
    return int(((bearing + 180 / SECTORS) % 360) // (360 / SECTORS))


def ring(km):
    """0..len(RING_EDGES) for a distance in km; an edge starts the next ring."""
    return bisect.bisect_right(RING_EDGES, km)


def grid(g):
    """A 4- or 6-character grid as distance_bearing takes it, else ""."""
    g = (g or "").strip()[:6]
    if len(g) == 5:
        g = g[:4]
    return g if _GRID.fullmatch(g) and g[:4].upper() != "AA00" else ""


def place(a, b):
    """(sector, ring, km) great circle from grid a to grid b; None when
    either isn't a grid or they are the same square (under 1 km)."""
    km, deg = distance_bearing(grid(a), grid(b))
    if km is None or km < 1:
        return None
    return sector(deg), ring(km), km
