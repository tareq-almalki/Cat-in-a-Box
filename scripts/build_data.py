"""Download the source data and write data/processed/*.parquet.

    python scripts/build_data.py                 # everything; HURDAT2 at the revision pinned in config.py
    python scripts/build_data.py --latest        # newest HURDAT2 on the NHC data page instead
    python scripts/build_data.py --force         # download again even if the raw files exist
    python scripts/build_data.py --only quakes   # one dataset: hurdat, quakes or ibtracs

This is the only code that fetches data for data/. It also writes data/raw/README.md,
recording the source, size, SHA-256 and download time of every raw file.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import config  # noqa: E402
from src import quakes as qk  # noqa: E402
from src.hurdat import parse_hurdat2, storm_summary  # noqa: E402
from src.ibtracs import parse_ibtracs  # noqa: E402

MANIFEST = config.RAW_DIR / "manifest.json"


def discover_latest_atl() -> str:
    html = qk.http_get(config.NHC_DATA_PAGE, timeout=60).text
    m = re.search(r'href="/data/hurdat/(hurdat2-1851-\d{4}-\d+\.txt)"', html)
    if not m:
        raise RuntimeError("could not find the Atlantic HURDAT2 link on the NHC data page")
    return m.group(1)


def download(url: str, dest: Path, force: bool) -> dict:
    if dest.exists() and not force:
        print(f"  have {dest.name} (use --force to re-download)")
    else:
        print(f"  downloading {url}")
        dest.write_bytes(qk.http_get(url, tries=3).content)
    data = dest.read_bytes()
    return {
        "file": dest.name,
        "url": url,
        "bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "downloaded_utc": datetime.fromtimestamp(dest.stat().st_mtime, UTC).isoformat(timespec="seconds"),
    }


def write_raw_readme(manifest: dict) -> None:
    lines = [
        "# data/raw",
        "",
        "Written by `scripts/build_data.py`; don't edit by hand.",
        "The raw files are not in git. This table records what was downloaded.",
        "",
        "| dataset | file | source | bytes | sha256 | downloaded (UTC) |",
        "|---|---|---|---|---|---|",
    ]
    for key, m in sorted(manifest.items()):
        lines.append(
            f"| {key} | `{m['file']}` | {m['url']} | {m['bytes']:,} | `{m['sha256'][:16]}…` | {m['downloaded_utc']} |"
        )
    config.RAW_README.write_text("\n".join(lines) + "\n", encoding="utf-8")


def build_hurdat_atl(filename: str, force: bool) -> dict:
    print("HURDAT2 Atlantic")
    raw = config.RAW_DIR / filename
    meta = download(config.NHC_HURDAT_BASE + filename, raw, force)

    df = parse_hurdat2(raw)
    df.to_parquet(config.HURDAT_ATL_PARQUET, index=False)
    storms = storm_summary(df)
    storms.to_parquet(config.HURDAT_ATL_STORMS_PARQUET, index=False)
    print(
        f"  parsed {len(df):,} fixes, {len(storms):,} storms, "
        f"{int(df.year.min())}-{int(df.year.max())} -> {config.HURDAT_ATL_PARQUET.name}, "
        f"{config.HURDAT_ATL_STORMS_PARQUET.name}"
    )
    return meta


def build_quakes(force: bool) -> dict:
    """Every M ≥ QUAKE_MIN_MAG earthquake from QUAKE_CATALOG_START to today.

    ComCat stops at 20,000 events per query without saying so, so the time range is
    split (using the count endpoint) until each piece is under the cap. Each piece is
    saved as a raw CSV, and the parquet is built from those files.
    """
    print(f"USGS ComCat earthquakes, M>={config.QUAKE_MIN_MAG}")
    raw_dir = config.QUAKES_RAW_DIR
    raw_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = raw_dir / "chunks.json"
    have = json.loads(manifest_path.read_text()) if manifest_path.exists() and not force else None

    if have is None:
        for old in raw_dir.glob("*.csv"):
            old.unlink()
        start = pd.Timestamp(config.QUAKE_CATALOG_START)
        end = pd.Timestamp(datetime.now(UTC).date())
        count = lambda a, b: qk.comcat_count(a, b, config.QUAKE_MIN_MAG)  # noqa: E731
        chunks = qk.plan_chunks(count, start, end)
        print(f"  {len(chunks)} queries for {start.date()} -> {end.date()} (<= {config.USGS_MAX_EVENTS_PER_QUERY:,} each)")
        files = []
        for a, b in chunks:
            name = f"comcat_m{config.QUAKE_MIN_MAG:g}_{a:%Y%m%d}_{b:%Y%m%d}.csv"
            text = qk.comcat_csv(a, b, config.QUAKE_MIN_MAG)
            n = text.count(chr(10)) - 1
            if n >= config.USGS_MAX_EVENTS_PER_QUERY:
                raise RuntimeError(f"{name}: hit the 20k cap; results would be truncated")
            (raw_dir / name).write_text(text, encoding="utf-8")
            files.append({"file": name, "start": str(a.date()), "end": str(b.date()), "events": n})
            print(f"  {name}: {n:,} events")
        have = {
            "query": {"url": config.USGS_QUERY_URL, "minmagnitude": config.QUAKE_MIN_MAG,
                      "eventtype": "earthquake", "start": str(start.date()), "end": str(end.date())},
            "downloaded_utc": datetime.now(UTC).isoformat(timespec="seconds"),
            "chunks": files,
        }
        manifest_path.write_text(json.dumps(have, indent=2) + chr(10))
    else:
        print(f"  have {len(have['chunks'])} chunk files (use --force to re-download)")

    parts = [qk.parse_comcat_csv((raw_dir / c["file"]).read_text(encoding="utf-8")) for c in have["chunks"]]
    df = pd.concat(parts, ignore_index=True)
    n_dup = df["id"].duplicated().sum()
    df = df.drop_duplicates("id").sort_values("time").reset_index(drop=True)
    df.to_parquet(config.QUAKES_PARQUET, index=False)
    print(f"  {len(df):,} events ({n_dup} duplicate ids across chunk edges dropped) -> {config.QUAKES_PARQUET.name}")

    blob = "".join(sorted(json.dumps(c, sort_keys=True) for c in have["chunks"])).encode()
    return {
        "file": f"comcat/ ({len(have['chunks'])} CSV chunks)",
        "url": f"{config.USGS_QUERY_URL}?minmagnitude={config.QUAKE_MIN_MAG:g}&eventtype=earthquake"
               f"&starttime={have['query']['start']}&endtime={have['query']['end']}",
        "bytes": sum((raw_dir / c["file"]).stat().st_size for c in have["chunks"]),
        "sha256": hashlib.sha256(blob).hexdigest(),
        "downloaded_utc": have["downloaded_utc"],
    }


def build_ibtracs(force: bool) -> dict:
    """IBTrACS v04r01, one CSV per basin (Atlantic excluded), into one track parquet."""
    print("IBTrACS global tropical cyclones")
    raw_dir = config.IBTRACS_RAW_DIR
    raw_dir.mkdir(parents=True, exist_ok=True)
    metas, parts = [], []
    for basin in config.IBTRACS_BASINS:
        name = config.IBTRACS_FILE.format(basin=basin)
        metas.append(download(config.IBTRACS_BASE + name, raw_dir / name, force))
        df = parse_ibtracs(raw_dir / name)
        print(f"  {basin}: {df.storm_id.nunique():,} storms, {len(df):,} fixes")
        parts.append(df)
    tracks = pd.concat(parts, ignore_index=True).drop_duplicates(["storm_id", "datetime"])
    tracks = tracks.sort_values(["storm_id", "datetime"], kind="stable").reset_index(drop=True)
    tracks.to_parquet(config.IBTRACS_PARQUET, index=False)
    storm_summary(tracks).to_parquet(config.IBTRACS_STORMS_PARQUET, index=False)
    with_wind = tracks.groupby("storm_id").wind_kt.apply(lambda s: s.notna().any()).sum()
    print(f"  {tracks.storm_id.nunique():,} storms ({with_wind:,} with USA winds) -> {config.IBTRACS_PARQUET.name}")
    return {
        "file": f"ibtracs/ ({len(metas)} basin CSVs: {', '.join(config.IBTRACS_BASINS)})",
        "url": config.IBTRACS_BASE + config.IBTRACS_FILE.format(basin="{basin}"),
        "bytes": sum(m["bytes"] for m in metas),
        "sha256": hashlib.sha256("".join(m["sha256"] for m in metas).encode()).hexdigest(),
        "downloaded_utc": max(m["downloaded_utc"] for m in metas),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--latest", action="store_true", help="use newest HURDAT2 file on the NHC site")
    ap.add_argument("--force", action="store_true", help="re-download raw files")
    ap.add_argument("--only", choices=["hurdat", "quakes", "ibtracs"], help="build just one dataset")
    args = ap.parse_args()

    config.RAW_DIR.mkdir(parents=True, exist_ok=True)
    config.PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    manifest = json.loads(MANIFEST.read_text()) if MANIFEST.exists() else {}

    if args.only in (None, "hurdat"):
        atl_file = discover_latest_atl() if args.latest else config.HURDAT_ATL_FILE
        if atl_file != config.HURDAT_ATL_FILE:
            print(f"note: newest file {atl_file} differs from pinned {config.HURDAT_ATL_FILE}; "
                  "update config.HURDAT_ATL_FILE to pin it")
        manifest["hurdat2_atlantic"] = build_hurdat_atl(atl_file, args.force)
    if args.only in (None, "quakes"):
        manifest["usgs_comcat_m5"] = build_quakes(args.force)
    if args.only in (None, "ibtracs"):
        manifest["ibtracs_v04r01"] = build_ibtracs(args.force)

    MANIFEST.write_text(json.dumps(manifest, indent=2) + "\n")
    write_raw_readme(manifest)
    print("done.")


if __name__ == "__main__":
    main()
