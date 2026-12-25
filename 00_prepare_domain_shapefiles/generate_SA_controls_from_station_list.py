#!/usr/bin/env python3
"""Build the full SA inventory and 1980–2019 controls from a station-ID list.

Reuses the existing multibasin generator's shapefile/bounding-box validation.
Reports individual failures and writes a task list containing only ready controls.
"""

import argparse
import csv
import importlib.util
import json
from pathlib import Path
import re

REPO = Path(__file__).resolve().parents[1]
DELINEATIONS = Path("/work/comphyd_lab/share/dataset_develop/camels_southAmer/basin_delineation/outputs/v02")


def read_stations(path):
    stations = []
    seen = set()
    for number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        site = line.strip()
        if not site or site.startswith("#"):
            continue
        if not re.fullmatch(r"[A-Z]{2}_[A-Za-z0-9_]+", site):
            raise ValueError(f"Invalid station ID at line {number}: {site}")
        if site in seen:
            raise ValueError(f"Duplicate station ID at line {number}: {site}")
        seen.add(site)
        stations.append(site)
    if not stations:
        raise ValueError("The station list is empty")
    return stations


def settings(text):
    return {line.split("|", 1)[0].strip(): line.split("|", 1)[1].split("#", 1)[0].strip()
            for line in text.splitlines() if "|" in line and not line.lstrip().startswith("#")}


def inventory_rows(stations, source_root, prototype):
    for site in stations:
        row = dict(prototype)
        row.update(domain_name=site, control_file=f"control_{site}.txt",
                   source_directory=str(source_root / site / "cwarhm_exports/tdx_nested_preview/shapefiles"),
                   catchment_shp_file=f"catchment/{site}_catchment.shp",
                   river_network_shp_file=f"river_network/{site}_river_network.shp",
                   river_basin_shp_file=f"river_basins/{site}_river_basins.shp")
        yield row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stations", type=Path, default=REPO / "stations_with_cwarhm_exports.txt")
    parser.add_argument("--source-root", type=Path, default=DELINEATIONS)
    parser.add_argument("--template", type=Path, default=REPO / "0_control_files/control_CAMELS_SA_1980_2019_template.txt")
    parser.add_argument("--schema-csv", type=Path, default=REPO / "0_control_files/CAMELS_SA_control_file_inputs_test.csv")
    parser.add_argument("--output-dir", type=Path, default=REPO / "0_control_files/CAMELS_SA_1980_2019")
    parser.add_argument("--inventory-only", action="store_true", help="Write the inventory without reading ARC shapefiles or creating controls")
    parser.add_argument("--overwrite", action="store_true", help="Replace differing controls in the selected output directory")
    parser.add_argument("--limit", type=int, help="Select the first N stations for a small test")
    args = parser.parse_args()
    stations = read_stations(args.stations)
    if args.limit is not None:
        if args.limit < 1:
            parser.error("--limit must be positive")
        stations = stations[:args.limit]
    template_text = args.template.read_text()
    config = settings(template_text)
    required = {"forcing_raw_time": "1980,2019", "experiment_time_start": "1980-01-01 00:00",
                "experiment_time_end": "2019-12-31 23:00", "forcing_emearth_precip": "prcp"}
    for key, value in required.items():
        if config.get(key) != value:
            raise ValueError(f"Template must set {key} | {value}")
    with args.schema_csv.open(newline="") as stream:
        reader = csv.DictReader(stream)
        prototype = next(reader)
        fieldnames = reader.fieldnames
    rows = list(inventory_rows(stations, args.source_root.expanduser().resolve(), prototype))
    output = args.output_dir.expanduser().resolve()
    output.mkdir(parents=True, exist_ok=True)
    inventory = output / "CAMELS_SA_control_file_inputs.csv"
    with inventory.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    print(f"Stations selected: {len(stations)}\nPeriod: 1980–2019\nInventory: {inventory}\nModel output root: {config['root_path']}", flush=True)
    if args.inventory_only:
        print("Inventory only: no controls generated or validated.")
        return
    spec = importlib.util.spec_from_file_location("multibasin_generator", Path(__file__).with_name("0_generate_multibasin_control_files.py"))
    generator = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(generator)
    template_lines = template_text.splitlines(keepends=True)
    soil_dir = generator.validate_shared_data(template_lines)
    ready, failures = [], []
    created = retained = 0
    manifest_path = output / "control_generation_summary.json"
    manifest = {"status": "running", "station_list": str(args.stations.resolve()), "stations_selected": len(stations),
                "period": "1980–2019", "root_path": config["root_path"], "template": str(args.template.resolve())}
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    taskfile = output / "multibasin_preprocessing_CAMELS_SA_1980_2019.txt"
    with taskfile.open("w") as tasks:
        for index, row in enumerate(rows, 1):
            site = row["domain_name"]
            destination = output / f"control_{site}.txt"
            try:
                lines, _, _, _ = generator.build_control(template_lines, row, 0.25, "prcp", soil_dir)
                text = "".join(lines)
                if destination.exists() and destination.read_text() == text:
                    retained += 1
                    status = "RETAINED"
                else:
                    if destination.exists() and not args.overwrite:
                        raise FileExistsError(f"Existing control differs: {destination}. Use --overwrite to replace it.")
                    temporary = destination.with_suffix(".txt.tmp")
                    temporary.write_text(text)
                    temporary.replace(destination)
                    created += 1
                    status = "CREATED"
                ready.append(str(destination))
                tasks.write(str(destination) + "\n")
                tasks.flush()
                print(f"{index}/{len(rows)} {site}: {status}", flush=True)
            except Exception as error:
                failures.append({"station": site, "error": str(error)})
                print(f"{index}/{len(rows)} {site}: FAILED — {error}", flush=True)
    failure_file = output / "control_generation_failures.csv"
    with failure_file.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=["station", "error"])
        writer.writeheader()
        writer.writerows(failures)
    manifest.update(status="completed" if not failures else "completed_with_failures", controls_created=created,
                    controls_retained=retained, controls_ready=len(ready), failures=len(failures),
                    task_file=str(taskfile), failure_file=str(failure_file))
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"\nDONE: selected={len(stations)}, created={created}, retained={retained}, failed={len(failures)}\nReady controls: {taskfile}\nFailures: {failure_file}", flush=True)
    if failures:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
