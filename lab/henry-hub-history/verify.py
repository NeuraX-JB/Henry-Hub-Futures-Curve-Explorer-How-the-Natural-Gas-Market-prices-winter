#!/usr/bin/env python3
"""Compare the viewer's embedded snapshot with the original Henry Hub workbook, offline."""
import argparse
import base64
import gzip
import json
import re
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("html", type=Path, help="Standalone viewer, usually index.html")
parser.add_argument("xlsx", type=Path, nargs="?", help="Original Henry Hub workbook")
args = parser.parse_args()
blobs = re.findall(r"H4sI[A-Za-z0-9+/=]{200000,}", args.html.read_text(encoding="utf-8"))
if len(blobs) != 1:
    raise SystemExit("Expected one embedded gzip payload.")
data = json.loads(gzip.decompress(base64.b64decode(blobs[0], validate=True)))
sizes = {"Weeks": (1916, 17), "Daily": (9579, 23), "Years": (37, 12),
         "Releases": (1041, 9), "Inventory": (1721, 12), "Guide": (27, 3)}
rel_id = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"

def check(actual, expected, location):
    if actual != expected:
        raise SystemExit(f"{location}: got {actual!r}, expected {expected!r}")

for name, (count, width) in sizes.items():
    check(len(data[name]), count, name)
    for i, row in enumerate(data[name]):
        check(len(row), width, f"{name} row {i+8}")
    if name in data["urls"]:
        check(len(data["urls"][name]), count, name+" source links")

if args.xlsx is not None:
    with ZipFile(args.xlsx) as z:
        names = [s.get("name") for s in ET.fromstring(z.read("xl/workbook.xml")).find("{*}sheets")]
        check(names, list(sizes), "Sheet order")
        for idx, name in enumerate(names, 1):
            count, width = sizes[name]
            rows = data[name]
            check(len(rows), count, name)
            sheet = ET.fromstring(z.read(f"xl/worksheets/sheet{idx}.xml"))
            originals = [row for row in sheet.find("{*}sheetData") if int(row.get("r")) >= 8]
            check(len(originals), count, name + " workbook rows")
            for i, orig in enumerate(originals):
                check(int(orig.get("r")), i+8, name + " row index")
                check(len(rows[i]), width, f"{name} row {i+8}")
                expected = [None] * width
                for cell in orig:
                    ref = cell.get("r")
                    value = cell.findtext("{*}v")
                    if value is not None and ref[0] != "A":
                        if cell.get("t", "n") == "n":
                            value = round(float(value), 4)
                        expected[ord(ref[0])-ord("B")] = value
                check(rows[i], expected, f"{name} row {i+8}")
            if name in data["urls"]:
                rels = ET.fromstring(z.read(f"xl/worksheets/_rels/sheet{idx}.xml.rels"))
                urls = {r.get("Id"): r.get("Target") for r in rels}
                expected = [None] * count
                for h in sheet.find("{*}hyperlinks"):
                    if rel_id in h.attrib:
                        expected[int(h.get("ref")[1:])-8] = urls[h.get(rel_id)]
                check(data["urls"][name], expected, name + " source URLs")
            print(f"{name}: {count:,} rows verified")

groups = defaultdict(list)
sessions = []
for r in data["Daily"]:
    if not r[7] or not r[7].strip():
        raise SystemExit(f"Missing note for Excel date {r[0]}")
    if r[3] is not None:
        d = date(1899, 12, 30) + timedelta(days=r[0])
        groups[r[0]-d.weekday()].append(r)
        sessions.append(r)
check(len(groups), 1916, "Weeks")
for w in data["Weeks"]:
    days = groups[w[2]]
    check((w[3], w[4], w[16]), (max(d[3] for d in days), min(d[4] for d in days), len(days)),
          f"Week {w[0]}-{w[1]}")
    daily = {r[0]:r[3:5] for r in days}
    for offset in range(5):
        check(w[6+2*offset:8+2*offset], daily.get(w[2]+offset, [None, None]),
              f"Week {w[0]}-{w[1]} weekday {offset+1}")
check(len(sessions), 9222, "Trading sessions")
check((min(r[4] for r in sessions), max(r[3] for r in sessions)), (1.04, 15.78), "Price extremes")
print("PASS: 9,579 daily notes, 9,222 sessions, 1,916 weekly ranges, low 1.040, high 15.780.")
