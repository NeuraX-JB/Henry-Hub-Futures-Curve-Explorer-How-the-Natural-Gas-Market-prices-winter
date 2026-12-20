#!/usr/bin/env python3
"""Refresh public EIA and NOAA CPC sources, validate, then write the shared CSV snapshot."""
import argparse
import csv
import hashlib
import io
import json
import math
import os
import re
import tempfile
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import xlrd

EIA = "https://www.eia.gov/dnav/ng/hist_xls/"
CPC = "https://ftp.cpc.ncep.noaa.gov/htdocs/degree_days/weighted/daily_data/"
CPC_FIRST_YEAR = 1981
STORAGE = EIA + "NW2_EPG0_SWO_R48_BCFw.xls"
STORAGE_HTML = "https://www.eia.gov/dnav/ng/hist/nw2_epg0_swo_r48_bcfw.htm"
BULLETIN = "https://ir.eia.gov/ngs/wngsr.csv"
SPOT = EIA + "RNGWHHDd.xls"
METHODOLOGY = "https://ir.eia.gov/ngs/methodology.html"
CPC_INFO = "https://www.cpc.ncep.noaa.gov/products/analysis_monitoring/cdus/degree_days/"
EIA_ATTRIBUTION = "https://www.eia.gov/dnav/ng/TblDefs/ng_pri_fut_tbldef2.asp"
ONE_DAY = timedelta(days=1)


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def download(url):
    for attempt in range(3):
        try:
            req = Request(url, headers={"User-Agent": "Henry-Hub-Research/1.0 (public data snapshot)"})
            with urlopen(req, timeout=35) as response:
                blob = response.read()
                metadata = {"url": url, "retrieved_at_utc": utc_now(), "last_modified": response.headers.get("Last-Modified"),
                            "sha256": hashlib.sha256(blob).hexdigest(), "bytes": len(blob)}
                return blob, metadata
        except (OSError, TimeoutError) as error:
            if (isinstance(error, HTTPError) and 400 <= error.code < 500 and error.code != 429) or attempt == 2:
                raise
            time.sleep(2 ** attempt)


def read_eia(blob, source_key, as_of):
    book = xlrd.open_workbook(file_contents=blob)
    sheet = book.sheet_by_name("Data 1")
    if sheet.cell_value(1, 1) != source_key:
        raise ValueError(f"Unexpected EIA source key: {sheet.cell_value(1, 1)}")
    out = {}
    omitted = Counter()
    for i in range(3, sheet.nrows):
        excel_date, value, *_ = sheet.row_values(i)
        if not isinstance(excel_date, (float, int)):
            raise ValueError(f"Invalid EIA date at row {i + 1}")
        label = xlrd.xldate_as_datetime(excel_date, book.datemode).date()
        if label > as_of:
            raise ValueError(f"EIA observation in the future: {label}")
        if label in out:
            raise ValueError(f"Duplicate EIA observation: {label}")
        if not isinstance(value, (float, int)):
            if str(value).strip().upper() in {"", "NA", "N/A", "--", "-", "W"}:
                omitted["missing_numeric_value"] += 1
                continue
            raise ValueError(f"Invalid EIA value on {label}: {value!r}")
        if not math.isfinite(value):
            raise ValueError(f"Nonfinite EIA value at {label}")
        out[label] = value
    return out, dict(omitted)


class StorageHistoryTable(HTMLParser):
    """Collect direct cells from nested HTML table rows."""
    def __init__(self):
        super().__init__()
        self.frames = []
        self.rows = []

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.frames.append(([], None))
        elif tag in {"td", "th"} and self.frames:
            cells, _ = self.frames[-1]
            self.frames[-1] = (cells, [])

    def handle_data(self, data):
        if self.frames and self.frames[-1][1] is not None:
            self.frames[-1][1].append(data)

    def handle_endtag(self, tag):
        if not self.frames:
            return
        cells, parts = self.frames[-1]
        if tag in {"td", "th"} and parts is not None:
            cells.append(" ".join("".join(parts).split()))
            self.frames[-1] = (cells, None)
        elif tag == "tr":
            self.frames.pop()
            self.rows.append(cells)


def read_storage_html(blob, as_of):
    page = blob.decode("utf-8-sig", errors="replace")
    if "Lower 48 States Natural Gas Working Underground Storage (Billion Cubic Feet)" not in page:
        raise ValueError("Unexpected EIA storage history page identity")
    table = StorageHistoryTable()
    table.feed(page)
    table.close()
    out = {}
    omitted = Counter()
    for cells in table.rows:
        if not cells or not re.fullmatch(r"\d{4}-[A-Za-z]{3}", cells[0]):
            continue
        year_month = datetime.strptime(cells[0], "%Y-%b").date()
        if len(cells[1:]) % 2:
            raise ValueError("Invalid EIA storage history row layout")
        for day, value in zip(cells[1::2], cells[2::2]):
            if not day and not value:
                continue
            if not re.fullmatch(r"\d{2}/\d{2}", day):
                raise ValueError(f"Invalid EIA storage date: {day!r}")
            month, date_number = map(int, day.split("/"))
            label = date(year_month.year, month, date_number)
            if month != year_month.month or label.weekday() != 4 or label > as_of or label in out:
                raise ValueError(f"Unexpected or duplicate EIA storage date: {label}")
            if value.upper() in {"", "NA", "N/A", "--", "-", "W"}:
                omitted["missing_numeric_value"] += 1
                continue
            if not re.fullmatch(r"(?:\d{1,3}(?:,\d{3})+|\d+)", value):
                raise ValueError(f"Invalid EIA storage value on {label}: {value!r}")
            out[label] = float(value.replace(",", ""))
    if not out:
        raise ValueError("No rows found in EIA storage history")
    return out, dict(omitted)


def load_cached_storage(as_of, folder):
    meta = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))["sources"]["storage"]
    raw = (folder / "storage.csv").read_bytes()
    if meta["file"] != "storage.csv" or hashlib.sha256(raw).hexdigest() != meta["sha256"]:
        raise ValueError("Cached storage file does not match its saved manifest")
    vals = {}
    for row in csv.DictReader(io.StringIO(raw.decode("utf-8"))):
        day = date.fromisoformat(row["week_ending"])
        if day > as_of or day in vals:
            raise ValueError("Invalid cached storage date")
        vals[day] = float(row["working_gas_bcf"])
    if not vals or len(vals) != meta["row_count"]:
        raise ValueError("Cached storage series is incomplete")
    bulletin, receipt = download(BULLETIN)
    rows = list(csv.reader(io.StringIO(bulletin.decode("utf-8-sig"))))
    match = re.search(r"Week Ending (\w+ \d+, \d{4})", " ".join(r[0] for r in rows[:5] if r), re.I)
    if not match or "lower 48" not in " ".join(r[0] for r in rows[:3] if r).lower():
        raise ValueError("EIA bulletin has no verified Lower 48 week")
    week = datetime.strptime(match[1], "%B %d, %Y").date()
    total, = [r for r in rows if r and r[0].strip().lower() == "total"]
    if week != max(vals) or (vals[week], vals.get(week - timedelta(days=7))) != (
        float(total[1].replace(",", "")), float(total[4].replace(",", ""))
    ):
        raise ValueError("Cached storage is not current with the official EIA bulletin")
    return vals, meta.get("omitted_source_cells", {}), {**meta, "status": "cached",
        "fallback_verification": receipt}


def load_spot(as_of, folder):
    try:
        blob, meta = download(SPOT)
    except HTTPError as error:
        if error.code not in {403, 429}:
            raise
        meta = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))["sources"]["spot"]
        raw = (folder / "spot.csv").read_bytes()
        if meta["file"] != "spot.csv" or hashlib.sha256(raw).hexdigest() != meta["sha256"]:
            raise ValueError("Cached spot file failed its saved manifest checksum")
        rows = list(csv.DictReader(io.StringIO(raw.decode("utf-8"))))
        values = {date.fromisoformat(r["date"]): float(r["usd_per_mmbtu"]) for r in rows}
        if len(values) != len(rows) or len(values) != meta["row_count"] or max(values) > as_of:
            raise ValueError("Cached spot series failed validation")
        print(f"EIA spot workbook returned HTTP {error.code}; keeping dated last-good spot data.")
        return values, meta.get("omitted_source_cells", {}), {**meta, "status": "cached"}
    values, omitted = read_eia(blob, "RNGWHHD", as_of)
    return values, omitted, meta


def load_storage(as_of, folder=None):
    try:
        blob, meta = download(STORAGE)
    except HTTPError as error:
        if error.code not in {403, 429}:
            raise
        print(f"EIA storage workbook returned HTTP {error.code}; using EIA's public weekly history table.")
        try:
            blob, meta = download(STORAGE_HTML)
        except HTTPError as fallback_error:
            if folder is None or fallback_error.code not in {403, 429}:
                raise
            print("Both history endpoints blocked; reconciling last-good storage to the current EIA bulletin.")
            return load_cached_storage(as_of, folder)
        values, omitted = read_storage_html(blob, as_of)
    else:
        values, omitted = read_eia(blob, "NW2_EPG0_SWO_R48_BCF", as_of)
    return values, omitted, meta


def storage_rows(observations):
    out = []
    previous = None
    for label, value in sorted(observations.items()):
        if label.weekday() != 4 or value < 0 or not value.is_integer():
            raise ValueError(f"Invalid Friday storage stock at {label}")
        delta = int(value) - previous[1] if previous and (label - previous[0]).days == 7 else None
        out.append([label.isoformat(), int(value), delta])
        previous = (label, int(value))
    return out


def load_noaa(spec):
    year, kind = spec
    blob, meta = download(f"{CPC}{year}/Population.{kind}.txt")
    lines = blob.decode("utf-8-sig").splitlines()
    if f"Product: Daily {kind} Degree Days" not in lines or "Weights: Population" not in lines:
        raise ValueError(f"Unexpected NOAA source identity: {meta['url']}")
    dates, = [line.split("|")[1:] for line in lines if line.startswith("Region|")]
    values, = [line.split("|")[1:] for line in lines if line.startswith("CONUS|")]
    if len(dates) != len(values):
        raise ValueError(f"NOAA CONUS row length mismatch: {meta['url']}")
    out = {}
    for text_date, value in zip(dates, values):
        if not re.fullmatch(r"\d{8}", text_date):
            raise ValueError(f"Bad NOAA date {text_date!r} in {year}")
        label = date(int(text_date[:4]), int(text_date[4:6]), int(text_date[6:]))
        if label.year != year or label in out:
            raise ValueError(f"Unexpected or duplicate NOAA date {label}")
        if value.strip() in {"", "NA", "N/A", "M", "NaN", "-9999", "-999", "-99", "9999"}:
            out[label] = None
        else:
            degrees = int(value)
            if not 0 <= degrees < 150:
                raise ValueError(f"Invalid CONUS {kind} at {label}: {degrees}")
            out[label] = degrees
    return kind, out, meta


def weather_rows(heating, cooling, as_of):
    """Friday is the storage reference date. Weather days cover the preceding Fri–Thu."""
    start = min(min(heating), min(cooling))
    final = min(max(heating), max(cooling), as_of - ONE_DAY)
    friday = start + timedelta(days=7)
    friday += timedelta(days=(4 - friday.weekday()) % 7)
    rows, omitted = [], []
    while friday <= min(final + ONE_DAY, as_of):
        days = [friday - timedelta(days=d) for d in range(7, 0, -1)]
        if all(heating.get(d) is not None and cooling.get(d) is not None for d in days):
            rows.append([friday.isoformat(), sum(heating[d] for d in days), sum(cooling[d] for d in days),
                         days[0].isoformat(), days[-1].isoformat()])
        else:
            omitted.append(friday.isoformat())
        friday += timedelta(days=7)
    return rows, omitted


def write_source(folder, name, header, rows, units, description, url, inputs, extra):
    target = folder / f"{name}.csv"
    with target.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)
    return {
        "status": "ok", "file": target.name, "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
        "row_count": len(rows), "min_date": rows[0][0], "max_date": rows[-1][0],
        "downloaded_at_utc": max(item["retrieved_at_utc"] for item in inputs),
        "source_url": url, "units": units, "description": description,
        "raw_inputs": sorted(inputs, key=lambda i: i["url"]), **extra,
    }


def refresh(output_dir):
    as_of = datetime.now(timezone.utc).date()
    output_dir.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=6) as pool:
        storage_request = pool.submit(load_storage, as_of, output_dir)
        spot_request = pool.submit(load_spot, as_of, output_dir)
        specs = [(year, kind) for year in range(CPC_FIRST_YEAR, as_of.year + 1) for kind in ("Heating", "Cooling")]
        weather_requests = {spec: pool.submit(load_noaa, spec) for spec in specs}
        inventory, skipped_storage, storage_meta = storage_request.result()
        spot, skipped_spot, spot_meta = spot_request.result()
        hdd, cdd, raw_weather = {}, {}, []
        for spec, request in weather_requests.items():
            try:
                kind, readings, metadata = request.result()
            except HTTPError as error:
                # At the year's turn a product may not yet exist. Complete prior years are required.
                if error.code == 404 and spec[0] == as_of.year and as_of.month == 1 and as_of.day <= 7:
                    continue
                raise
            bucket = hdd if kind == "Heating" else cdd
            bucket.update(readings)
            raw_weather.append(metadata)
    storage = storage_rows(inventory)
    daily_spot = [[d.isoformat(), f"{v:.2f}"] for d, v in sorted(spot.items())]
    weather, incomplete = weather_rows(hdd, cdd, as_of)
    last_complete_raw_day = max(
        day for day, value in hdd.items()
        if day <= as_of and value is not None and cdd.get(day) is not None
    )
    if len(storage) < 500 or len(daily_spot) < 4000 or len(weather) < 1500:
        raise ValueError("Source histories are much shorter than expected. No files updated.")
    if (as_of - max(inventory)).days > 35 or (as_of - max(spot)).days > 35 or (as_of - date.fromisoformat(weather[-1][0])).days > 35:
        raise ValueError("A recent source is more than 35 days behind the refresh date. No files updated.")
    with tempfile.TemporaryDirectory(dir=output_dir) as temp:
        temp = Path(temp)
        sources = {}
        if storage_meta.get("status") == "cached":
            (temp / "storage.csv").write_bytes((output_dir / "storage.csv").read_bytes())
            sources["storage"] = storage_meta
        else:
            sources["storage"] = write_source(temp, "storage", ["week_ending", "working_gas_bcf", "change_bcf"], storage,
            "Bcf", "Lower 48 states working gas in underground storage on Friday. Change is this week's reported stock minus the immediately preceding Friday's stock.",
            storage_meta["url"], [storage_meta], {"geography": "Lower 48 states", "method_url": METHODOLOGY,
            "release_rule": "Normally published the following Thursday at 10:30 a.m. Eastern; holidays may change the date or time.",
            "release_schedule_url": "https://ir.eia.gov/ngs/schedule.html",
            "basis": "Net stock change. EIA's implied flow can differ when inventory is reclassified.",
            "omitted_source_cells": skipped_storage})
        if spot_meta.get("status") == "cached":
            (temp / "spot.csv").write_bytes((output_dir / "spot.csv").read_bytes())
            sources["spot"] = spot_meta
        else:
            sources["spot"] = write_source(temp, "spot", ["date", "usd_per_mmbtu"], daily_spot, "USD/MMBtu",
            "Henry Hub natural gas daily cash price as published by EIA. Only numeric observations are included. Holidays and other missing observations are never filled.",
            SPOT, [spot_meta], {"geography": "Henry Hub, Louisiana", "upstream_provider": "Refinitiv, an LSEG business, via the U.S. Energy Information Administration",
            "release_rule": "Daily market observations appear in EIA's weekly spot and futures price release. The EIA table shows the next release date.",
            "release_schedule_url": "https://www.eia.gov/dnav/ng/ng_pri_fut_s1_d.htm",
            "method_url": EIA_ATTRIBUTION, "omitted_source_cells": skipped_spot})
        sources["weather"] = write_source(temp, "weather", ["week_ending", "hdd", "cdd", "period_start", "period_end"], weather,
            "°F-days (65°F base)", "CONUS population-weighted heating and cooling degree days. Sum of seven reported daily values from the previous Friday through Thursday. The Friday label aligns the observation to EIA storage.",
            CPC, raw_weather, {"geography": "Contiguous United States (CONUS)", "weight": "NOAA CPC Population weighting",
            "method_url": CPC_INFO, "aggregation": "Observed daily CONUS rows from Population.Heating.txt and Population.Cooling.txt. Both must be present for all seven dates.",
            "release_rule": "CPC posts daily observations. Each seven-day total becomes available when both heating and cooling observations cover the preceding Friday through Thursday.",
            "excluded_incomplete_weeks": incomplete, "last_complete_raw_day": last_complete_raw_day.isoformat()})
        manifest = {"schema_version": 1, "generated_at_utc": utc_now(), "sources": sources}
        (temp / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        for name in ["storage.csv", "weather.csv", "spot.csv", "manifest.json"]:
            os.replace(temp / name, output_dir / name)
    for name, info in sources.items():
        print(f"{name}: {info['row_count']:,} observations {info['min_date']} .. {info['max_date']}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=Path(__file__).resolve().parent)
    refresh(parser.parse_args().output_dir)
