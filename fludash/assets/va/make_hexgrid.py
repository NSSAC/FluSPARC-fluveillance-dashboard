#!/usr/bin/env python3
"""Build the Virginia hex map (fludash/assets/va/hexgrid.json) from county boundaries.

Each hex is one cell of a grid laid over Virginia; it belongs to the health district that covers
most of its land. Small districts (the independent cities: Alexandria, Arlington, Norfolk, ...) that
win no cell take the cell where they have the most land, from a neighbour that has cells to spare,
so every district has at least one. The result keeps the shape of the state; districts get space
roughly in proportion to their land area.

    python fludash/assets/va/make_hexgrid.py [--cols 26] [--preview out.png]

Boundaries: Census TIGERweb, generalized 1:500k counties (land only), ACS 2023 vintage. They are
downloaded once into fludash/assets/va/.cache/ (gitignored). Locality -> district from
localities.csv. Run this again only to change the layout; the dashboard reads hexgrid.json.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import sys
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from fludash.geo import VA_DISTRICTS, VA_REGIONS, va_code  # noqa: E402

URL = ("https://tigerweb.geo.census.gov/arcgis/rest/services/Generalized_ACS2023/State_County/MapServer/11/query?"
       + urllib.parse.urlencode({"where": "STATE='51'", "outFields": "GEOID,NAME", "returnGeometry": "true",
                                 "maxAllowableOffset": "0.003", "outSR": "4326", "f": "geojson"}))
CACHE = HERE / ".cache" / "va_counties_500k.geojson"
OUT = HERE / "hexgrid.json"
KX = math.cos(math.radians(37.6))           # degrees of longitude -> degrees of latitude at Virginia
S3 = math.sqrt(3)


def counties():
    if not CACHE.exists():
        CACHE.parent.mkdir(exist_ok=True)
        req = urllib.request.Request(URL, headers={"User-Agent": "fludash-hexgrid"})
        CACHE.write_bytes(urllib.request.urlopen(req, timeout=120).read())
    feats = json.loads(CACHE.read_text())["features"]
    dist = {r["fips"]: va_code(r["district"]) for r in csv.DictReader(open(HERE / "localities.csv"))}
    polys = []                                    # (district, [ring, ...], bbox) in projected coordinates
    for f in feats:
        g, d = f["geometry"], dist[f["properties"]["GEOID"]]
        parts = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
        for part in parts:
            rings = [[(x * KX, -y) for x, y in ring] for ring in part]
            xs, ys = [p[0] for p in rings[0]], [p[1] for p in rings[0]]
            polys.append((d, rings, (min(xs), min(ys), max(xs), max(ys))))
    return polys


def inside(x, y, ring):
    c = False
    for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            c = not c
    return c


def where(x, y, polys):
    for d, rings, (a, b, c, e) in polys:
        if a <= x <= c and b <= y <= e and inside(x, y, rings[0]) and not any(inside(x, y, h) for h in rings[1:]):
            return d
    return None


def neighbours(r, c):
    o = r % 2                                     # odd rows are shifted half a hex right
    return [(r, c - 1), (r, c + 1), (r - 1, c - 1 + o), (r - 1, c + o), (r + 1, c - 1 + o), (r + 1, c + o)]


def build(ncol: int, thr: float):
    polys = counties()
    x0 = min(p[2][0] for p in polys); x1 = max(p[2][2] for p in polys)
    y0 = min(p[2][1] for p in polys); y1 = max(p[2][3] for p in polys)
    W = (x1 - x0) / (ncol - 0.5)
    R = W / S3
    nrow = int((y1 - y0) / (1.5 * R)) + 2
    # sample points on a small triangular lattice inside a hex of radius R
    samp, n = [], 6
    for i in range(-n, n + 1):
        for j in range(-n, n + 1):
            px, py = (i + 0.5 * j) * R / n, j * S3 / 2 * R / n
            if abs(py) <= S3 / 2 * R * 0.999 and abs(px) * S3 / 2 + abs(py) / 2 <= S3 / 2 * R * 0.999:
                samp.append((py, px))             # rotated: pointy-top hexes
    share, centre = {}, {}
    for r in range(nrow):
        for c in range(ncol + 1):
            cx, cy = x0 + W / 2 + (c + 0.5 * (r % 2)) * W - W / 2, y0 + r * 1.5 * R
            cnt = Counter(where(cx + dx, cy + dy, polys) for dx, dy in samp)
            land = sum(v for k, v in cnt.items() if k)
            if land:
                share[(r, c)] = {k: v / len(samp) for k, v in cnt.items() if k}
                centre[(r, c)] = (cx, cy)
    cell = {rc: max(s, key=s.get) for rc, s in share.items() if sum(s.values()) >= thr}
    # every district gets at least one cell: one "seed" cell per district, chosen together so the
    # seeds sit where each district has the most land (an assignment problem), then the other
    # cells go to the district with the most land in them
    from scipy.optimize import linear_sum_assignment
    codes = [d[0] for d in VA_DISTRICTS]
    rcs = sorted(share)
    def cost(d, rc):                  # sqrt favours small districts' best cells; a cell next to the
        v = share[rc].get(d, 0)       # district's land is allowed when there is no room on it
        if v:
            return -v ** 0.5
        return 1.0 if any(share.get(nb, {}).get(d) for nb in neighbours(*rc)) else 100.0
    di, ci = linear_sum_assignment([[cost(d, rc) for rc in rcs] for d in codes])
    for i, j in zip(di, ci):
        if cost(codes[i], rcs[j]) >= 100:
            raise SystemExit(f"no cell for district {codes[i]}")
        cell[rcs[j]] = codes[i]
    return cell, centre, share, (R, W)


def layout(cell, centre):
    by = defaultdict(list)
    for rc, d in cell.items():
        by[d].append(rc)
    labels = {}
    for d, rcs in by.items():                     # label on the most inland cell, nearest the middle
        mx = sum(centre[k][0] for k in rcs) / len(rcs); my = sum(centre[k][1] for k in rcs) / len(rcs)
        labels[d] = min(rcs, key=lambda k: (-sum(cell.get(nb) == d for nb in neighbours(*k)),
                                            (centre[k][0] - mx) ** 2 + (centre[k][1] - my) ** 2))
    reg = {c: r for c, _, r in VA_DISTRICTS}
    rlabels = {}
    for rc_code, *_ in VA_REGIONS:
        rcs = [k for k, d in cell.items() if reg[d] == rc_code]
        mx = sum(centre[k][0] for k in rcs) / len(rcs); my = sum(centre[k][1] for k in rcs) / len(rcs)
        rlabels[rc_code] = min(rcs, key=lambda k: (-sum(reg.get(cell.get(nb)) == rc_code for nb in neighbours(*k)) // 6,
                                                   (centre[k][0] - mx) ** 2 + (centre[k][1] - my) ** 2))
    # the statewide "VA" patch: a hex and its 6 neighbours, at the first free place at the top left that
    # does not touch a district. The middle hex comes first; it carries the name.
    va = next([(r, c), *neighbours(r, c)] for r in range(1, 6) for c in range(1, 8)
              if not any(k in cell or any(nb in cell for nb in neighbours(*k)) for k in [(r, c), *neighbours(r, c)]))
    labels["VA"] = va[0]
    return labels, rlabels, va


def disconnected(cell):
    bad = []
    for d in set(cell.values()):
        rcs = [k for k, v in cell.items() if v == d]
        seen, todo = {rcs[0]}, [rcs[0]]
        while todo:
            for nb in neighbours(*todo.pop()):
                if cell.get(nb) == d and nb not in seen:
                    seen.add(nb); todo.append(nb)
        if len(seen) < len(rcs):
            bad.append(d)
    return sorted(bad)


def preview(path, cell, labels, va):
    from PIL import Image, ImageDraw
    R = 14; W = S3 * R
    reg = {c: r for c, _, r in VA_DISTRICTS}
    pal = {"CEN": (230, 159, 0), "EAS": (86, 180, 233), "NOR": (0, 158, 115), "NW": (204, 121, 167), "SW": (213, 94, 0)}
    rmax = max(r for r, _ in cell); cmax = max(c for _, c in cell)
    im = Image.new("RGB", (int((cmax + 2) * W), int((rmax + 2) * 1.5 * R + R)), "white")
    dr = ImageDraw.Draw(im)
    for (r, c), d in list(cell.items()) + [(k, "VA") for k in va]:
        cx, cy = W / 2 + (c + 0.5 * (r % 2)) * W, R + r * 1.5 * R
        pts = [(cx + R * math.cos(math.radians(60 * k - 90)), cy + R * math.sin(math.radians(60 * k - 90))) for k in range(6)]
        dr.polygon(pts, fill=pal.get(reg.get(d), (200, 200, 200)), outline="white")
        if labels.get(d) == (r, c):
            dr.text((cx - 8, cy - 5), d, fill="black")
    im.save(path)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--cols", type=int, default=26, help="hexes across the widest part of the state")
    ap.add_argument("--land", type=float, default=0.33, help="share of a hex that must be land to keep it")
    ap.add_argument("--preview", help="also write a PNG preview (needs Pillow)")
    a = ap.parse_args(argv)
    cell, centre, share, _ = build(a.cols, a.land)
    labels, rlabels, va = layout(cell, centre)
    n = Counter(cell.values())
    print(f"{len(cell)} cells; per district: min {min(n.values())}, max {max(n.values())}; "
          f"single-cell: {sorted(d for d, k in n.items() if k == 1)}")
    if disconnected(cell):
        print("not contiguous:", disconnected(cell))
    out = {"source": "Census TIGERweb generalized 1:500k counties (ACS 2023); fludash/assets/va/make_hexgrid.py "
                     f"--cols {a.cols} --land {a.land}",
           "cells": [[r, c, d] for (r, c), d in sorted(cell.items())] + [[r, c, "VA"] for r, c in sorted(va)],
           "labels": {d: list(k) for d, k in sorted(labels.items())},
           "region_labels": {d: list(k) for d, k in sorted(rlabels.items())}}
    OUT.write_text(json.dumps(out, separators=(",", ":")) + "\n")
    print("wrote", OUT)
    if a.preview:
        preview(a.preview, cell, labels, va)


if __name__ == "__main__":
    main()
