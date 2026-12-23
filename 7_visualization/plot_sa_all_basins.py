#!/usr/bin/env python3
"""Plot all SA test catchments together, one PNG per preprocessing input type.

Defaults: job 52273818, all six stations, January 2000 through December 2001.
Run with --help for a different job, month range, or station selection.
"""

import argparse
import calendar
from contextlib import ExitStack
import json
from pathlib import Path

from nwam_visualization import Run, configure_proj, raster_panel, values_by_hru


STATIONS = ["AR_12206", "BR_14310000", "CL_05722002", "CO_51027020", "GF_9104000101", "PE_1178"]
# source archive, title, displayed units, multiplier, offset, colormap
WEATHER = {
    "pptrate": ("EM_Earth", "Total precipitation", "mm", 1.0, 0.0, "Blues"),
    "airtemp": ("EM_Earth", "Mean air temperature", "°C", 1.0, -273.15, "coolwarm"),
    "airpres": ("ERA5", "Mean air pressure", "kPa", 0.001, 0.0, "viridis"),
    "spechum": ("ERA5", "Mean specific humidity", "g/kg", 1000.0, 0.0, "YlGnBu"),
    "windspd": ("ERA5", "Mean wind speed", "m/s", 1.0, 0.0, "viridis"),
    "SWRadAtm": ("ERA5", "Mean downward shortwave radiation", "W/m²", 1.0, 0.0, "inferno"),
    "LWRadAtm": ("ERA5", "Mean downward longwave radiation", "W/m²", 1.0, 0.0, "magma"),
}
GEOSPATIAL = {
    "elevation": ("Elevation", "m", "terrain", None, "parameter_dem_tif_path", "parameters/dem/5_elevation", "parameter_dem_tif_name"),
    "soilTypeIndex": ("Soil class", "class", "tab20", 12, "parameter_soil_domain_path", "parameters/soilclass/2_soil_classes_domain", "parameter_soil_tif_name"),
    "vegTypeIndex": ("Land cover", "IGBP class", "tab20", 17, "parameter_land_mode_path", "parameters/landclass/7_mode_land_class", "parameter_land_tif_name"),
}


def month_range(start, end):
    def parse(value):
        if len(value) != 6 or not value.isdigit():
            raise ValueError("Months must use YYYYMM, for example 200001")
        year, month = int(value[:4]), int(value[4:])
        if not 1 <= year <= 9998 or not 1 <= month <= 12:
            raise ValueError(f"Invalid month: {value}")
        return year * 12 + month - 1

    first, last = parse(start), parse(end)
    if first > last:
        raise ValueError("Start month is after end month")
    return [f"{value // 12:04d}{value % 12 + 1:02d}" for value in range(first, last + 1)]


def forcing_paths(run, month):
    return {
        "ERA5": run.domain / f"forcing/1_raw_data/ERA5_prepared/ERA5_SUMMA_{month}.nc",
        "EM_Earth": run.domain / f"forcing/1_raw_data/EM_Earth_prepared/EM_Earth_SUMMA_{month}.nc",
        "SUMMA": run.domain / f"forcing/4_SUMMA_input/NWAM_SUMMA_forcing_{month}.nc",
    }


def raster_path(run, spec):
    return run.path(spec[4], spec[5]) / run.settings[spec[6]]


def expected_times(month, seconds):
    import numpy as np

    year, number = int(month[:4]), int(month[4:])
    duration = calendar.monthrange(year, number)[1] * 86400
    if seconds <= 0 or duration % seconds:
        raise ValueError(f"Time step {seconds} does not divide the month {month}")
    start = np.datetime64(f"{year:04d}-{number:02d}-01T00:00:00", "s")
    return start + np.arange(duration // seconds) * np.timedelta64(seconds, "s")


def add_month(total, values):
    import xarray as xr

    if total is None:
        return values
    total, values = xr.align(total, values, join="exact")
    return total + values


def aggregate_weather(run, catchment, months):
    """Read one month at a time, preserving grid coordinates and matching HRUs."""
    import numpy as np
    import xarray as xr

    field = run.settings["catchment_shp_hruid"]
    target_ids = catchment[field]
    seconds = int(run.settings["forcing_time_step_size"])
    totals = {variable: {"source": None, "hru": None} for variable in WEATHER}
    samples = 0
    for month in months:
        print(f"  {run.site}: meteorology {month}", flush=True)
        paths = forcing_paths(run, month)
        with ExitStack() as stack:
            datasets = {key: stack.enter_context(xr.open_dataset(path)) for key, path in paths.items()}
            expected = expected_times(month, seconds)
            for product, dataset in datasets.items():
                if not np.array_equal(dataset["time"].values, expected):
                    raise ValueError(f"{run.site}: incomplete or shifted timestamps in {paths[product]}")
            for variable, spec in WEATHER.items():
                source = datasets[spec[0]][variable]
                final = datasets["SUMMA"][variable]
                if not bool(np.isfinite(final).all().values):
                    raise ValueError(f"{run.site}: non-finite SUMMA {variable} in {month}")
                # Sums allow time-weighted means across unequal month lengths.
                grid_sum = source.sum("time", skipna=False, dtype="float64").load()
                hru_sum = final.sum("time", skipna=False, dtype="float64").load()
                aligned = values_by_hru(datasets["SUMMA"], hru_sum, target_ids)
                aligned = xr.DataArray(aligned, dims="hru", coords={"hru": target_ids.to_numpy()})
                totals[variable]["source"] = add_month(totals[variable]["source"], grid_sum)
                totals[variable]["hru"] = add_month(totals[variable]["hru"], aligned)
            samples += len(expected)
    for variable, spec in WEATHER.items():
        factor = seconds if variable == "pptrate" else 1.0 / samples
        for kind in ("source", "hru"):
            totals[variable][kind] = totals[variable][kind] * factor * spec[3] + spec[4]
    return totals, samples


def axes_for(count, title):
    import matplotlib.pyplot as plt

    figure, axes = plt.subplots(count, 2, squeeze=False, figsize=(12, 3.6 * count), constrained_layout=True)
    figure.suptitle(title, fontsize=15)
    return figure, axes


def label_axes(axes, geographic=True):
    for ax in axes:
        ax.set_xlabel("Longitude [degrees east]" if geographic else "Easting [m]", fontsize=8)
        ax.set_ylabel("Latitude [degrees north]" if geographic else "Northing [m]", fontsize=8)
        ax.tick_params(labelsize=8)


def shared_bar(figure, axes, cmap, low, high, label, classes=None):
    from matplotlib.cm import ScalarMappable
    from matplotlib.colors import Normalize

    bar = figure.colorbar(ScalarMappable(norm=Normalize(low, high), cmap=cmap), ax=list(axes.flat), label=label, shrink=0.9)
    if classes:
        bar.set_ticks(range(1, classes + 1))


def finite_limits(arrays):
    import numpy as np

    low, high = float("inf"), float("-inf")
    for array in arrays:
        values = np.ma.asarray(array).compressed()
        values = values[np.isfinite(values)]
        if len(values):
            low, high = min(low, float(values.min())), max(high, float(values.max()))
    if low == float("inf"):
        raise ValueError("No finite values to plot")
    return low, high if high > low else low + 1.0


def save(figure, path, dpi):
    import matplotlib.pyplot as plt

    figure.savefig(path, dpi=dpi, bbox_inches="tight")
    plt.close(figure)
    print(f"Saved: {path}", flush=True)


def plot_catchments(basins, output, dpi):
    import geopandas as gpd

    figure, axes = axes_for(len(basins), "Prepared SUMMA catchments and mizuRoute river networks")
    for row, basin in enumerate(basins):
        run, catchment = basin["run"], basin["catchment"]
        grus = catchment[[run.settings["catchment_shp_gruid"], "geometry"]].dissolve(by=run.settings["catchment_shp_gruid"])
        catchment.boundary.plot(ax=axes[row, 0], color="darkorange", linewidth=0.5)
        grus.boundary.plot(ax=axes[row, 0], color="black", linewidth=0.8)
        routing = gpd.read_file(run.shapefile("river_basins")).to_crs(4326)
        rivers = gpd.read_file(run.shapefile("river_network")).to_crs(4326)
        routing.boundary.plot(ax=axes[row, 1], color="black", linewidth=0.4)
        rivers.plot(ax=axes[row, 1], color="steelblue", linewidth=1)
        axes[row, 0].set_title(f"{run.site}: HRUs (orange), GRUs (black)", fontsize=10)
        axes[row, 1].set_title(f"{run.site}: routing basins and rivers", fontsize=10)
        label_axes(axes[row])
    path = output / "catchments_and_rivers.png"
    save(figure, path, dpi)
    return path


def plot_grids(basins, output, dpi):
    import geopandas as gpd

    figure, axes = axes_for(len(basins), "Forcing grids (blue) and prepared HRUs (black)")
    for row, basin in enumerate(basins):
        run, catchment = basin["run"], basin["catchment"]
        for column, (product, key) in enumerate([("ERA5", "forcing_era5_shape_name"), ("EM_Earth", "forcing_emearth_shape_name")]):
            filename = run.path("forcing_shape_path", "shapefiles/forcing") / run.settings.get(key, f"{product}_grid.shp")
            grid = gpd.read_file(filename).to_crs(4326)
            grid.boundary.plot(ax=axes[row, column], color="steelblue", linewidth=0.6)
            catchment.boundary.plot(ax=axes[row, column], color="black", linewidth=0.4)
            axes[row, column].set_title(f"{run.site}: {product}", fontsize=10)
        label_axes(axes[row])
    path = output / "forcing_grids.png"
    save(figure, path, dpi)
    return path


def plot_weather(basins, variable, output, period, dpi):
    spec = WEATHER[variable]
    arrays = [basin["weather"][variable][kind].values for basin in basins for kind in ("source", "hru")]
    low, high = finite_limits(arrays)
    if variable == "pptrate":
        low = min(0.0, low)
    figure, axes = axes_for(len(basins), f"{spec[1]} [{spec[2]}] | {period}")
    for row, basin in enumerate(basins):
        run, catchment = basin["run"], basin["catchment"].copy()
        data = basin["weather"][variable]
        data["source"].plot(ax=axes[row, 0], cmap=spec[5], vmin=low, vmax=high, add_colorbar=False)
        catchment.boundary.plot(ax=axes[row, 0], color="black", linewidth=0.3)
        catchment["value"] = data["hru"].values
        catchment.plot(ax=axes[row, 1], column="value", cmap=spec[5], vmin=low, vmax=high, edgecolor="black", linewidth=0.3)
        axes[row, 1].set_xlim(axes[row, 0].get_xlim())
        axes[row, 1].set_ylim(axes[row, 0].get_ylim())
        axes[row, 0].set_title(f"{run.site}: {spec[0]} source grid", fontsize=10)
        axes[row, 1].set_title(f"{run.site}: SUMMA-ready HRUs", fontsize=10)
        label_axes(axes[row])
    shared_bar(figure, axes, spec[5], low, high, spec[2])
    path = output / f"met_{variable}.png"
    save(figure, path, dpi)
    return path


def plot_geospatial(basins, variable, output, dpi):
    import matplotlib.pyplot as plt
    import rasterio

    spec = GEOSPATIAL[variable]
    samples = []
    for basin in basins:
        with rasterio.open(raster_path(basin["run"], spec)) as raster:
            samples.append(raster.read(1, masked=True, out_shape=(min(1200, raster.height), min(1200, raster.width))))
        samples.append(basin["catchment"][variable].to_numpy())
    low, high = (0.5, spec[3] + 0.5) if spec[3] else finite_limits(samples)
    cmap = plt.get_cmap(spec[2], spec[3]) if spec[3] else plt.get_cmap(spec[2])
    figure, axes = axes_for(len(basins), f"{spec[0]}: domain raster and SUMMA HRU attributes")
    for row, basin in enumerate(basins):
        run, catchment = basin["run"], basin["catchment"]
        filename = raster_path(run, spec)
        raster_panel(axes[row, 0], filename, catchment, cmap, low, high, categorical=bool(spec[3]))
        with rasterio.open(filename) as raster:
            mapped = catchment.to_crs(raster.crs)
            geographic = raster.crs.is_geographic
        mapped.plot(ax=axes[row, 1], column=variable, cmap=cmap, vmin=low, vmax=high, edgecolor="black", linewidth=0.3,
                    missing_kwds={"color": "lightgrey"})
        axes[row, 1].set_xlim(axes[row, 0].get_xlim())
        axes[row, 1].set_ylim(axes[row, 0].get_ylim())
        axes[row, 0].set_title(f"{run.site}: domain raster", fontsize=10)
        axes[row, 1].set_title(f"{run.site}: SUMMA HRU {spec[0].lower()}", fontsize=10)
        label_axes(axes[row], geographic)
    shared_bar(figure, axes, cmap, low, high, spec[1], spec[3])
    path = output / f"geo_{variable}.png"
    save(figure, path, dpi)
    return path


def main():
    repo = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-root", type=Path, default=repo / "outputs/v02_test/runs/job_52273818")
    parser.add_argument("--stations", nargs="+", default=STATIONS)
    parser.add_argument("--start-month", default="200001")
    parser.add_argument("--end-month", default="200112")
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--env-prefix", type=Path, default=Path("/work/comphyd_lab/users/nvasquez/envs/nwam"))
    parser.add_argument("--dpi", type=int, default=150)
    args = parser.parse_args()
    months = month_range(args.start_month, args.end_month)
    if args.dpi <= 0 or len(set(args.stations)) != len(args.stations):
        parser.error("DPI must be positive and station IDs must be unique")
    if any(not site or any(char not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-" for char in site) for site in args.stations):
        parser.error("Invalid station ID")
    configure_proj(args.env_prefix / "share/proj")
    import matplotlib

    matplotlib.use("Agg")
    import geopandas as gpd
    import numpy as np
    import xarray as xr

    runs = [Run(args.run_root / f"domain_{site}/_job_controls/control_{site}.txt") for site in args.stations]
    missing = []
    for run, site in zip(runs, args.stations):
        if run.site != site or run.domain.resolve() != (args.run_root / f"domain_{site}").resolve():
            raise ValueError(f"Control does not point to the selected job/station: {run.control_file}")
        files = [run.shapefile(kind) for kind in ("catchment", "river_basins", "river_network")]
        files += [run.path("forcing_shape_path", "shapefiles/forcing") / run.settings.get(key, default)
                  for key, default in [("forcing_era5_shape_name", "ERA5_grid.shp"), ("forcing_emearth_shape_name", "EM_Earth_grid.shp")]]
        files += [raster_path(run, spec) for spec in GEOSPATIAL.values()]
        files.append(run.path("settings_summa_path", "settings/SUMMA") / run.settings["settings_summa_attributes"])
        files += [path for month in months for path in forcing_paths(run, month).values()]
        missing += [str(path) for path in files if not path.is_file()]
    if missing:
        raise FileNotFoundError("Missing required preprocessing products:\n" + "\n".join(missing))
    basins = []
    summary = []
    for run in runs:
        print(f"Reading {run.site}", flush=True)
        catchment = gpd.read_file(run.shapefile("catchment")).to_crs(4326)
        field = run.settings["catchment_shp_hruid"]
        attribute_file = run.path("settings_summa_path", "settings/SUMMA") / run.settings["settings_summa_attributes"]
        with xr.open_dataset(attribute_file) as ds:
            for variable in GEOSPATIAL:
                catchment[variable] = values_by_hru(ds, ds[variable], catchment[field])
                catchment.loc[catchment[variable] == -999, variable] = np.nan
        weather, samples = aggregate_weather(run, catchment, months)
        basins.append({"run": run, "catchment": catchment, "weather": weather})
        summary.append({"station": run.site, "control": str(run.control_file), "hrus": len(catchment), "time_steps": samples,
                        "weather_ranges": {variable: [float(data["hru"].min()), float(data["hru"].max())] for variable, data in weather.items()}})
    output = args.output_dir or args.run_root / "visualization" / f"all_basins_{args.start_month}_{args.end_month}"
    output.mkdir(parents=True, exist_ok=True)
    figures = [plot_catchments(basins, output, args.dpi), plot_grids(basins, output, args.dpi)]
    period = f"{args.start_month[:4]}-{args.start_month[4:]} to {args.end_month[:4]}-{args.end_month[4:]}"
    figures += [plot_weather(basins, variable, output, period, args.dpi) for variable in WEATHER]
    figures += [plot_geospatial(basins, variable, output, args.dpi) for variable in GEOSPATIAL]
    manifest = {"run_root": str(args.run_root), "start_month": args.start_month, "end_month": args.end_month,
                "aggregation": "Period precipitation total; time-step-weighted means for all other meteorological variables",
                "weather_units": {variable: spec[2] for variable, spec in WEATHER.items()}, "basins": summary,
                "figures": [str(path) for path in figures]}
    (output / "figure_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"DONE: {len(figures)} PNGs, {len(basins)} catchments per PNG; output {output}", flush=True)


if __name__ == "__main__":
    main()
