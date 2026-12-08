#!/usr/bin/env python3
"""Build the static dive-log site from a Subsurface XML export.

    python3 scripts/build.py                 # reads vvinod.xml, writes docs/
    python3 scripts/build.py --log other.xml

What it does
  * parses every <dive> in the Subsurface log
  * drops dives inside excluded trips (default: the Sept-2012 trip that holds
    the dive computer's residual/junk dives)
  * renumbers the remaining dives chronologically (1..N)
  * collects photos for each dive (see README "Photos")
  * writes docs/data/dives.js, which docs/index.html renders

Only the Python standard library is required. If Pillow is installed, photos
are resized for the web and their EXIF (incl. GPS) is stripped; otherwise they
are copied as-is.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PHOTO_EXT = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
MAX_PROFILE_POINTS = 2000  # keep full resolution: the site computes deco/gas stats from it


# ---------------------------------------------------------------- helpers
def num(value: str | None) -> float | None:
    """'18.0 C' -> 18.0, '12%' -> 12.0, None -> None."""
    if not value:
        return None
    m = re.search(r"-?\d+(?:\.\d+)?", value)
    return float(m.group()) if m else None


def minutes_to_s(value: str | None) -> int | None:
    """'60:40 min' -> 3640."""
    if not value:
        return None
    m = re.match(r"\s*(\d+):(\d+)", value)
    return int(m.group(1)) * 60 + int(m.group(2)) if m else None


def text(el: ET.Element | None, tag: str) -> str | None:
    child = el.find(tag) if el is not None else None
    if child is None or child.text is None:
        return None
    return child.text.strip() or None


def downsample(points: list, limit: int) -> list:
    if len(points) <= limit:
        return points
    step = len(points) / limit
    out = [points[int(i * step)] for i in range(limit)]
    out[-1] = points[-1]
    return out


def clean(d: dict) -> dict:
    return {k: v for k, v in d.items() if v not in (None, "", [], {})}


# ---------------------------------------------------------------- parsing
def parse_sites(root: ET.Element) -> dict:
    sites = {}
    for s in root.iter("site"):
        gps = s.get("gps")
        lat = lon = None
        if gps:
            lat, lon = (float(x) for x in gps.split())
        country = None
        for g in s.findall("geo"):
            if g.get("cat") == "2":
                country = g.get("value")
        sites[s.get("uuid").strip()] = clean({
            "name": s.get("name"),
            "lat": lat,
            "lon": lon,
            "country": country,
            "description": s.get("description"),
        })
    return sites


def parse_profile(dc: ET.Element) -> tuple[list, dict]:
    """Return ([[t, depth, temp, pressure], ...], extra-info)."""
    pts, last_temp = [], None
    temps, pressures = [], []
    for s in dc.findall("sample"):
        t = minutes_to_s(s.get("time"))
        d = num(s.get("depth"))
        if t is None or d is None:
            continue
        tmp = num(s.get("temp"))
        p = num(s.get("pressure0"))
        if tmp is not None:
            last_temp = tmp
            temps.append(tmp)
        if p is not None:
            pressures.append(p)
        # pressure stays None where the transmitter gave no reading; the site interpolates
        pts.append([t, round(d, 2), last_temp, None if p is None else round(p, 2)])
    info = {
        "minTemp": min(temps) if temps else None,
        "startPressure": pressures[0] if pressures else None,
        "endPressure": pressures[-1] if pressures else None,
    }
    return downsample(pts, MAX_PROFILE_POINTS), info


def parse_dive(dv: ET.Element, sites: dict, trip: dict | None) -> dict:
    dc = dv.find("divecomputer")
    depth = dc.find("depth") if dc is not None else None
    profile, pinfo = parse_profile(dc) if dc is not None else ([], {})

    temp_el = dv.find("divetemperature")
    water = num(temp_el.get("water")) if temp_el is not None else None
    air = num(temp_el.get("air")) if temp_el is not None else None
    if water is None and dc is not None and dc.find("temperature") is not None:
        water = num(dc.find("temperature").get("water"))
    if water is None:
        water = pinfo.get("minTemp")

    cyl = dv.find("cylinder")
    cylinder = None
    if cyl is not None:
        o2 = num(cyl.get("o2"))
        cylinder = clean({
            "size": num(cyl.get("size")),
            "gas": f"EAN{round(o2)}" if o2 and round(o2) != 21 else "Air",
            "o2": round(o2 / 100, 3) if o2 else 0.21,
            "start": num(cyl.get("start")) or pinfo.get("startPressure"),
            "end": num(cyl.get("end")) or pinfo.get("endPressure"),
        })

    ws = dv.find("weightsystem")
    events = []
    if dc is not None:
        for e in dc.findall("event"):
            name = e.get("name", "")
            if name in ("bookmark", "ceiling (safety stop)") or "deco" in name:
                events.append({"t": minutes_to_s(e.get("time")),
                               "name": "safety stop" if "safety" in name else
                                       "deco" if "deco" in name else name})

    tags = [t.strip() for t in (dv.get("tags") or "").split(",") if t.strip()]
    site = sites.get((dv.get("divesiteid") or "").strip(), {})

    return clean({
        "date": dv.get("date"),
        "time": (dv.get("time") or "")[:5],
        "duration": minutes_to_s(dv.get("duration")),
        "maxDepth": num(depth.get("max")) if depth is not None else None,
        "meanDepth": round(num(depth.get("mean")), 1) if depth is not None and depth.get("mean") else None,
        "water": water,
        "air": air,
        "site": site.get("name"),
        "siteId": (dv.get("divesiteid") or "").strip() or None,
        "trip": (trip or {}).get("location"),
        "rating": int(dv.get("rating")) if dv.get("rating") else None,
        "visibility": int(dv.get("visibility")) if dv.get("visibility") else None,
        "current": int(dv.get("current")) if dv.get("current") else None,
        "sac": num(dv.get("sac")),
        "cns": num(dv.get("cns")),
        "salt": (num(dv.get("watersalinity")) or 1030) > 1010,
        "density": num(dv.get("watersalinity")) or 1030,  # g/l, for depth -> pressure
        "surfaceP": sp if (sp := num(dv.get("airpressure"))) and 0.5 < sp < 1.1 else None,
        "tags": tags,
        "buddy": text(dv, "buddy"),
        "guide": text(dv, "divemaster"),
        "notes": text(dv, "notes"),
        "suit": text(dv, "suit"),
        "weight": num(ws.get("weight")) if ws is not None else None,
        "cylinder": cylinder,
        "computer": dc.get("model") if dc is not None else None,
        "profile": profile,
        "manual": dc is not None and dc.get("model") == "manually added dive" or None,
        "events": events,
        "_pictures": [p.get("filename") for p in dv.findall("picture") if p.get("filename")],
    })


# ---------------------------------------------------------------- photos
def make_web_copy(src: Path, dst: Path, size: int, use_pil: bool) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists() and dst.stat().st_mtime >= src.stat().st_mtime:
        return
    if not use_pil:
        shutil.copy2(src, dst)
        return
    from PIL import Image, ImageOps
    with Image.open(src) as im:
        im = ImageOps.exif_transpose(im)  # honour rotation, then drop EXIF/GPS
        im.thumbnail((size, size))
        if im.mode not in ("RGB", "L"):
            im = im.convert("RGB")
        im.save(dst, "JPEG", quality=82, optimize=True, progressive=True)


def find_photos(dive: dict, photos_dir: Path) -> list[Path]:
    found: list[Path] = []
    # 1) photos linked to the dive inside Subsurface (File > Load media)
    for fn in dive.get("_pictures", []):
        p = Path(fn)
        for cand in (p, photos_dir / p.name, ROOT / p.name):
            if cand.is_file():
                found.append(cand)
                break
        else:
            print(f"  ! photo not found: {fn}", file=sys.stderr)
    # 2) folder convention: photos/<YYYY-MM-DD_HHMM>/
    key = f"{dive['date']}_{dive['time'].replace(':', '')}"
    folder = photos_dir / key
    if folder.is_dir():
        found += sorted(f for f in folder.iterdir() if f.suffix.lower() in PHOTO_EXT)
    # dedupe by resolved path
    seen, out = set(), []
    for f in found:
        r = f.resolve()
        if r not in seen:
            seen.add(r)
            out.append(f)
    return out


def load_captions(photos_dir: Path) -> dict:
    f = photos_dir / "captions.json"
    if f.is_file():
        return json.loads(f.read_text(encoding="utf-8"))
    return {}


# ---------------------------------------------------------------- main
def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--log", default=str(ROOT / "vvinod.xml"), help="Subsurface XML log")
    ap.add_argument("--photos", default=str(ROOT / "photos"), help="folder with original photos")
    ap.add_argument("--out", default=str(ROOT / "docs"), help="site folder (GitHub Pages root)")
    ap.add_argument("--exclude-trip", action="append", default=None,
                    help="skip trips whose date starts with this prefix (repeatable). Default: 2012-09")
    ap.add_argument("--hide-people", action="store_true", help="omit buddy and guide names")
    args = ap.parse_args()

    excludes = args.exclude_trip or ["2012-09"]
    out = Path(args.out)
    photos_dir = Path(args.photos)
    captions = load_captions(photos_dir)

    try:
        import PIL  # noqa: F401
        use_pil = True
    except ImportError:
        use_pil = False
        print("Pillow not installed: photos are copied full-size (pip install pillow)", file=sys.stderr)

    root = ET.parse(args.log).getroot()
    sites = parse_sites(root)

    dives, skipped = [], 0
    dives_el = root.find("dives")
    for node in dives_el:
        if node.tag == "trip":
            if any((node.get("date") or "").startswith(p) for p in excludes):
                skipped += len(node.findall("dive"))
                continue
            trip = {"location": node.get("location")}
            dives += [parse_dive(d, sites, trip) for d in node.findall("dive")]
        elif node.tag == "dive":
            if any((node.get("date") or "").startswith(p) for p in excludes):
                skipped += 1
                continue
            dives.append(parse_dive(node, sites, None))

    dives.sort(key=lambda d: (d["date"], d["time"]))

    photo_out = out / "photos"
    used_photo_files = set()
    for i, d in enumerate(dives, 1):
        d["n"] = i
        d["id"] = f"{d['date']}_{d['time'].replace(':', '')}"
        if args.hide_people:
            d.pop("buddy", None)
            d.pop("guide", None)
        photos = []
        for j, src in enumerate(find_photos(d, photos_dir), 1):
            base = f"{d['id']}_{j:02d}"
            full = f"{base}.jpg" if use_pil else f"{base}{src.suffix.lower()}"
            thumb = f"{base}_t.jpg" if use_pil else full
            make_web_copy(src, photo_out / full, 1800, use_pil)
            if thumb != full:
                make_web_copy(src, photo_out / thumb, 480, use_pil)
            used_photo_files.update({full, thumb})
            photos.append(clean({"src": f"photos/{full}", "thumb": f"photos/{thumb}",
                                 "caption": captions.get(src.name)}))
        d.pop("_pictures", None)
        if photos:
            d["photos"] = photos

    # remove web copies of photos that are no longer referenced
    if photo_out.is_dir():
        for f in photo_out.iterdir():
            if f.is_file() and f.name not in used_photo_files:
                f.unlink()

    used_sites = {d.get("siteId") for d in dives}
    data = {
        "generated": __import__("datetime").date.today().isoformat(),
        "sites": {k: v for k, v in sites.items() if k in used_sites},
        "dives": dives,
    }
    (out / "data").mkdir(parents=True, exist_ok=True)
    (out / "data" / "dives.js").write_text(
        "// generated by scripts/build.py - do not edit\nwindow.DIVELOG = "
        + json.dumps(data, ensure_ascii=False, separators=(",", ":")) + ";\n",
        encoding="utf-8")

    n_photos = sum(len(d.get("photos", [])) for d in dives)
    print(f"{len(dives)} dives written ({skipped} skipped from excluded trips), "
          f"{len(data['sites'])} sites, {n_photos} photos -> {out}")


if __name__ == "__main__":
    main()
