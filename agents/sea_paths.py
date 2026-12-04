"""Sea-lane paths for DRAWING open-ocean bypass routes on the map (display only; no computation uses them).

Source: the maritime transport network of Verschuur, Koks & Hall (2022), Nature Communications 13; Mendeley Data
doi:10.17632/vzzy3b9gg4.1 (CC BY 4.0), file Maritime_transport/maritime_network_flows.csv, saved in
data/verschuur2022/ (downloaded 4 Dec 2026, sha256 checked).

Why not the validation waypoints (A2): A2 has no points along East Africa, Indonesia or western South America, so
straight lines between them cross land on all three bypasses. The network's edges follow sea lanes.

Rule (decided 4 Dec 2026, display only):
- shortest path over the network's maritime-to-maritime edges, weighted by the edge 'distance';
- start: for a canal, its far end on the scenario side = the network node with the lowest latitude within
  CANAL_RADIUS_DEG of the canal point (Suez: the Red Sea end; Panama: the Pacific end), so the line never passes
  through the closed canal (checked by a test); for a strait, the nearest maritime node;
- end: the maritime node nearest the bypass point. The network has no node near Cape Horn (it goes through the
  Strait of Magellan), so that line ends about 3.7 degrees from the Cape Horn marker; the result says so.
LIMITATION: the costs and travel times still use great-circle distances (OPEN_ITEMS D1); the drawn path is longer.
"""
import csv
import heapq
import math
import re
from functools import lru_cache

from agents.reference_data import ROOT, port_by_id, ports

NETWORK_FILE = ROOT / "data" / "verschuur2022" / "Maritime_transport" / "maritime_network_flows.csv"
SOURCE = ("Verschuur, Koks & Hall (2022) maritime network, Mendeley Data doi:10.17632/vzzy3b9gg4.1 (CC BY 4.0); "
          "drawing only")
CANAL_RADIUS_DEG = {"P045": 2.0, "P049": 0.5}   # ASSUMPTION (display only): how far a canal's ends reach


def _points(wkt):
    return [tuple(map(float, p.split())) for p in re.findall(r"-?[\d.]+ -?[\d.]+", wkt)]   # (lon, lat)


@lru_cache(maxsize=None)
def _network():
    nodes, adj = {}, {}
    with open(NETWORK_FILE, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r["from_infra"] != "maritime" or r["to_infra"] != "maritime":
                continue
            pts = _points(r["geometry"])
            a, b, d = r["from_id"], r["to_id"], float(r["distance"])
            nodes.setdefault(a, pts[0])
            nodes.setdefault(b, pts[-1])
            adj.setdefault(a, []).append((b, d, pts))
            adj.setdefault(b, []).append((a, d, pts[::-1]))
    return nodes, adj


def _nearest(lat, lon, candidates=None):
    nodes, _ = _network()
    pool = candidates if candidates is not None else nodes
    return min(pool, key=lambda n: math.hypot(nodes[n][0] - lon, nodes[n][1] - lat))


def _start_node(port):
    nodes, _ = _network()
    radius = CANAL_RADIUS_DEG.get(port["port_id"])
    if radius is None:
        return _nearest(port["lat"], port["lon"])
    near = [n for n, (x, y) in nodes.items() if math.hypot(x - port["lon"], y - port["lat"]) <= radius]
    return min(near, key=lambda n: nodes[n][1])          # lowest latitude: Red Sea end / Pacific end


def _dijkstra(start, goal):
    _, adj = _network()
    dist, prev = {start: 0.0}, {}
    heap = [(0.0, start)]
    while heap:
        d, n = heapq.heappop(heap)
        if n == goal:
            break
        if d > dist.get(n, math.inf):
            continue
        for m, w, pts in adj.get(n, []):
            nd = d + w
            if nd < dist.get(m, math.inf):
                dist[m], prev[m] = nd, (n, pts)
                heapq.heappush(heap, (nd, m))
    if goal not in prev and goal != start:
        return None
    line, n = [], goal
    while n != start:
        p, pts = prev[n]
        line = list(pts[:-1]) + line if line else list(pts)   # pts runs p -> n; n is already line[0]
        n = p
    return line


@lru_cache(maxsize=None)
def bypass_paths():
    """[{from, to, points: [[lat, lon], ...], gap_to_marker_deg, source}] for every canal/strait -> bypass pair."""
    out = []
    for p in ports():
        for alt_id in p.get("alternate_ports", []):
            alt = port_by_id(alt_id)
            if not alt or alt.get("port_type") != "alternate_route":
                continue
            nodes, _ = _network()
            start, goal = _start_node(p), _nearest(alt["lat"], alt["lon"])
            line = _dijkstra(start, goal) or []
            end = nodes[goal]
            out.append({"from": p["port_id"], "to": alt["port_id"],
                        "points": [[round(lat, 4), round(lon, 4)] for lon, lat in line],
                        "gap_to_marker_deg": round(math.hypot(end[0] - alt["lon"], end[1] - alt["lat"]), 2),
                        "source": SOURCE})
    return out


@lru_cache(maxsize=None)
def route_paths():
    """[{route_id, name, segments: [[[lat, lon], ...], ...]}]: each route of routes.json drawn port to port, in the
    order of its key_ports, along the same maritime network (display only; Chrome check, 4 Dec 2026)."""
    from agents.reference_data import routes
    nodes, _ = _network()
    out = []
    for r in routes():
        stops = [port_by_id(pid) for pid in r.get("key_ports", [])]
        stops = [p for p in stops if p]
        segments = []
        for a, b in zip(stops, stops[1:]):
            line = _dijkstra(_nearest(a["lat"], a["lon"]), _nearest(b["lat"], b["lon"])) or []
            segments.append([[round(a["lat"], 4), round(a["lon"], 4)]]
                            + [[round(lat, 4), round(lon, 4)] for lon, lat in line]
                            + [[round(b["lat"], 4), round(b["lon"], 4)]])
        out.append({"route_id": r["route_id"], "name": r["name"], "segments": segments, "source": SOURCE})
    return out
