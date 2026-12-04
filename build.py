#!/usr/bin/env python3
"""Rebuild the ground station site's data from the raw capture archive.

Writes passes.json, images.json and images/ next to this script.
Only redoes work for files that changed since the last run (see .cache.json),
so it is cheap to run on a timer.
"""
import datetime
import glob
import json
import os
import re
import shutil

from PIL import Image

ROOT = "/srv/share/meteor-captures"
SITE = os.path.dirname(os.path.abspath(__file__))
IMG_DIR = os.path.join(SITE, "images")
CACHE_PATH = os.path.join(SITE, ".cache.json")
MAX_PX = 1200

cache = json.load(open(CACHE_PATH)) if os.path.exists(CACHE_PATH) else {}


def blank_lines(png):
    """Count rows of the raw channel 1 image that are blank (a signal dropout)."""
    key = "lines:" + png
    mt = os.path.getmtime(png)
    hit = cache.get(key)
    if hit and hit["mtime"] == mt:
        return hit["h"], hit["blank"]
    im = Image.open(png).convert("RGB")
    w, h = im.size
    data = im.tobytes()
    stride = w * 3
    blank = 0
    for r in range(h):
        row = data[r * stride: (r + 1) * stride]
        if max(row[::21]) <= 8:  # first byte of every 7th pixel
            blank += 1
    cache[key] = {"mtime": mt, "h": h, "blank": blank}
    return h, blank


def resized(src, dest_rel):
    """Make a 1200px JPEG copy of src at images/<dest_rel>, if it is new or changed."""
    dest = os.path.join(IMG_DIR, dest_rel)
    mt = os.path.getmtime(src)
    key = "img:" + dest_rel
    if not (os.path.exists(dest) and cache.get(key) == mt):
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        im = Image.open(src).convert("RGB")
        im.thumbnail((MAX_PX, MAX_PX), Image.LANCZOS)
        im.save(dest, "JPEG", quality=82)
        cache[key] = mt
    return "images/" + dest_rel


def folder_date(rel):
    """Date from a folder name like 11-8 or 10-16-26 (month-day[-yy])."""
    m = re.match(r"^(\d{1,2})-(\d{1,2})(?:-(\d{2}))?$", os.path.basename(rel))
    if not m:
        return None
    year = 2000 + int(m.group(3)) if m.group(3) else datetime.date.today().year
    try:
        return datetime.date(year, int(m.group(1)), int(m.group(2))).isoformat()
    except ValueError:
        return None


def load_json(path, default):
    return json.load(open(path)) if os.path.exists(path) else default


# The archive on this server only ever gains pass folders you've dropped onto
# it; it never holds every pass that's ever been published (older passes were
# built straight from the Mac and their raw folders never landed here). So we
# merge into the existing passes.json/images.json rather than replace them:
# only pass_ids we actually find under ROOT this run get (re)computed, and
# everything else is left untouched.
existing_passes = {p["pass_id"]: p for p in load_json(os.path.join(SITE, "passes.json"), [])}
existing_images_by_pid = {}
for im in load_json(os.path.join(SITE, "images.json"), []):
    existing_images_by_pid.setdefault(im["pass_id"], []).append(im)

scanned_pids = set()
new_passes_by_pid = {}
new_images_by_pid = {}
keep = set()
for f in sorted(glob.glob(ROOT + "/**/telemetry.json", recursive=True)):
    d = os.path.dirname(f)
    rel = os.path.relpath(d, ROOT)
    pid = rel.replace("/", "_")
    scanned_pids.add(pid)
    images = new_images_by_pid.setdefault(pid, [])
    try:
        t = json.load(open(f))
        ds = json.load(open(os.path.join(d, "dataset.json")))
        if not isinstance(t, list) or not isinstance(ds, dict):
            raise ValueError("empty telemetry.json or dataset.json")
    except Exception as e:  # a pass still being written, or a broken file
        print("skipping", rel, "-", e)
        continue
    notes = []
    ts = ds.get("timestamp")
    utc = None
    try:
        dt = datetime.datetime.fromtimestamp(ts, datetime.timezone.utc)
        if not 2000 < dt.year <= 2030:
            raise ValueError
        utc = dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    except Exception:
        notes.append("Corrupt timestamp in dataset.json")
    date = utc[:10] if utc else folder_date(rel)
    bad = sum(1 for r in t if r.get("msu_mr_set") == "Unknown")
    if bad:
        notes.append("%d garbled telemetry frame%s" % (bad, "" if bad == 1 else "s"))
    dig = [r["digital_tlm"] for r in t if "digital_tlm" in r]
    ana = [r["analog_tlm"] for r in t if "analog_tlm" in r]
    cadu = glob.glob(d + "/*.cadu")
    if not cadu:
        notes.append("No .cadu raw file kept")
    if not dig:
        notes.append("No digital status telemetry")
    ch1 = os.path.join(d, "MSU-MR", "MSU-MR-1.png")
    h, blank = blank_lines(ch1) if os.path.exists(ch1) else (None, None)

    def avg(k):
        v = [float(a[k]) for a in ana if k in a]
        return round(sum(v) / len(v), 2) if v else None

    lev = sorted({x.get("leveling_channel_123") for x in dig} - {None})
    covers = sorted({"%s/%s" % (x.get("protective_cover_1"), x.get("protective_cover_2")) for x in dig})

    # Your own edited images: m<n> / met<n> at the top of the pass folder, .png over .jpg.
    picks = {}
    for p in os.listdir(d):
        m = re.match(r"^(m|met)(\d+)\.(png|jpe?g)$", p, re.I)
        if not m:
            continue
        stem = (m.group(1) + m.group(2)).lower()
        is_png = m.group(3).lower() == "png"
        if stem not in picks or is_png:
            picks[stem] = (int(m.group(2)), m.group(1).lower(), p)
    mine = sorted(picks.values(), key=lambda x: (x[1] != "m", x[0]))
    for order, (_, _, name) in enumerate(mine, 1):
        dest_rel = "%s/%s.jpg" % (pid, os.path.splitext(name)[0].lower())
        keep.add(dest_rel)
        images.append(dict(pass_id=pid, file=name, path="%s/%s" % (rel, name), order=order,
                           url=resized(os.path.join(d, name), dest_rel), edited=True))
    if not mine:  # fall back to SatDump's gap-filled image
        for cand in ("msu_mr_rgb_MCIR_corrected.png", "msu_mr_rgb_MSA_corrected.png"):
            src = os.path.join(d, "MSU-MR (Filled)", cand)
            if os.path.exists(src):
                dest_rel = "%s/satdump.jpg" % pid
                keep.add(dest_rel)
                images.append(dict(pass_id=pid, file=cand, path="%s/MSU-MR (Filled)/%s" % (rel, cand),
                                   order=1, url=resized(src, dest_rel), edited=False))
                break

    new_passes_by_pid[pid] = dict(
        pass_id=pid, folder=rel, satellite=ds.get("satellite"), utc=utc, date=date,
        date_from="dataset.json" if utc else "folder name",
        frames=len(t), status_frames=len(dig), analog_frames=len(ana), garbled_frames=bad,
        scan_lines=h, blank_lines=blank,
        dropout_pct=round(100.0 * blank / h, 1) if h else None,
        cadu_kb=os.path.getsize(cadu[0]) // 1024 if cadu else None,
        instrument="MSU-MR #%s (%s)" % (t[0].get("msu_mr_id"), t[0].get("msu_mr_set")) if t else None,
        leveling_123="/".join(lev) or None, covers="; ".join(covers) or None,
        detector_temp_ch5=avg("Detector Temperature Channel 5"),
        hot_body_1_k=avg("Hot Body Temperature 1 (313K)"),
        hot_body_2_k=avg("Hot Body Temperature 2 (313K)"),
        lamp_current_ch1=avg("Lamp Current Channel 1"),
        edited_images=len(mine),
        notes="; ".join(notes) or None)

merged_passes = dict(existing_passes)
merged_passes.update(new_passes_by_pid)
passes = sorted(merged_passes.values(), key=lambda r: (r["date"] or "9999", r["utc"] or ""))

merged_images_by_pid = dict(existing_images_by_pid)
merged_images_by_pid.update(new_images_by_pid)
images = [im for pid in merged_images_by_pid for im in merged_images_by_pid[pid]]

# Remove resized images whose source is gone, but only for pass_ids we
# actually rescanned this run - we can't tell if an un-scanned pass's
# source is gone or just not archived on this server.
for p in glob.glob(IMG_DIR + "/**/*.jpg", recursive=True):
    rel = os.path.relpath(p, IMG_DIR)
    if rel.split(os.sep)[0] in scanned_pids and rel not in keep:
        os.remove(p)
        cache.pop("img:" + rel, None)
for p in glob.glob(IMG_DIR + "/*/"):
    if not os.listdir(p):
        shutil.rmtree(p)


def write_if_changed(path, obj):
    text = json.dumps(obj, indent=1) + "\n"
    if not os.path.exists(path) or open(path).read() != text:
        open(path, "w").write(text)


write_if_changed(os.path.join(SITE, "passes.json"), passes)
write_if_changed(os.path.join(SITE, "images.json"), images)
json.dump(cache, open(CACHE_PATH, "w"))
print("%d passes, %d images" % (len(passes), len(images)))
