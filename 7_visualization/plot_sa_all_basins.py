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


def plot_location(basins, output, dpi):
    """Continental context plus one detailed panel per prepared catchment."""
    import geopandas as gpd
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    from matplotlib.ticker import MaxNLocator

    countries = gpd.read_file(Path(__file__).parent / "assets/south_america_countries.geojson").to_crs(4326)
    rows = max(3, (len(basins) + 1) // 2)
    figure = plt.figure(figsize=(16, max(11, rows * 3.6)), constrained_layout=True)
    grid = figure.add_gridspec(rows, 4, width_ratios=[1.3, 1.3, 1, 1])
    overview = figure.add_subplot(grid[:, :2])
    overview.set_facecolor("#eaf3f8")
    countries.plot(ax=overview, color="#eeeae0", edgecolor="#9a9994", linewidth=0.55)
    # Country names give geographic context; omit the small neighboring islands.
    north_labels = {"Guyana": (-59, 8), "Suriname": (-54, 10), "French Guiana": (-44, 3)}
    for _, country in countries.iterrows():
        if country["name"] not in {"Panama", "Costa Rica", "Nicaragua", "Honduras", "Trinidad and Tobago", "Falkland Islands"}:
            point = country.geometry.representative_point()
            name = country["name"]
            if name in north_labels:
                overview.annotate(name, (point.x, point.y), xytext=north_labels[name], fontsize=7,
                                  ha="center", color="#66645e", fontstyle="italic", zorder=2,
                                  arrowprops={"arrowstyle": "-", "color": "#99978e", "linewidth": 0.5})
            else:
                x, y = (-75, -40) if name == "Chile" else (point.x, point.y)
                overview.text(x, y, name, ha="center", va="center", color="#66645e", fontsize=7, fontstyle="italic", zorder=2)
    colors = plt.get_cmap("tab10", max(1, len(basins)))
    handles = []
    for index, basin in enumerate(basins):
        run, catchment = basin["run"], basin["catchment"].to_crs(4326)
        whole = catchment[["geometry"]].dissolve()
        if whole.empty or whole.geometry.iloc[0].is_empty:
            raise ValueError(f"Empty catchment geometry: {run.site}")
        color = colors(index)
        point = whole.geometry.iloc[0].representative_point()
        whole.plot(ax=overview, facecolor=color, edgecolor=color, linewidth=1.2, alpha=0.8, zorder=3)
        overview.scatter(point.x, point.y, s=38, c=[color], edgecolors="white", linewidths=0.7, zorder=4)
        offset = (-18, 12) if index % 3 == 2 else (12, -18 if index % 3 == 0 else 10)
        overview.annotate(str(index + 1), (point.x, point.y), xytext=offset,
                          textcoords="offset points", fontsize=9, weight="bold", color=color,
                          bbox={"facecolor": "white", "edgecolor": color, "boxstyle": "round,pad=0.2", "alpha": 0.95},
                          arrowprops={"arrowstyle": "-", "color": color}, zorder=5)
        handles.append(Line2D([0], [0], marker="o", color="none", markerfacecolor=color,
                              markeredgecolor="white", markersize=8, label=f"{index + 1}. {run.site}"))
        detail = figure.add_subplot(grid[index // 2, 2 + index % 2])
        whole.plot(ax=detail, facecolor=color, edgecolor=color, alpha=0.25)
        catchment.boundary.plot(ax=detail, color="#555555", linewidth=0.35)
        whole.boundary.plot(ax=detail, color=color, linewidth=1.4)
        xmin, ymin, xmax, ymax = whole.total_bounds
        padx, pady = max((xmax - xmin) * 0.12, 0.01), max((ymax - ymin) * 0.12, 0.01)
        detail.set_xlim(xmin - padx, xmax + padx)
        detail.set_ylim(ymin - pady, ymax + pady)
        detail.set_title(f"{index + 1}. {run.site}", fontsize=10, color=color, weight="bold")
        detail.xaxis.set_major_locator(MaxNLocator(3))
        detail.yaxis.set_major_locator(MaxNLocator(3))
        detail.grid(alpha=0.15)
        label_axes([detail])
    overview.set_xlim(-85, -30)
    overview.set_ylim(-58, 14)
    overview.set_title("Catchment locations in South America", fontsize=15)
    overview.legend(handles=handles, loc="lower left", framealpha=0.95, fontsize=9)
    overview.grid(alpha=0.2, linestyle=":")
    label_axes([overview])
    figure.suptitle("South America test catchments — locations and basin detail", fontsize=16)
    figure.supxlabel("Markers locate an interior point of each catchment; detail panels show prepared HRU boundaries.\nBasemap: Natural Earth 1:110m v5.1.2 (public domain).", fontsize=9)
    path = output / "south_america_catchment_locations.png"
    save(figure, path, dpi)
    return path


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
    parser.add_argument("--location-only", action="store_true", help="Only plot the South America locator map; no forcing or parameter files needed")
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
        files = [run.shapefile("catchment")]
        if args.location_only:
            missing += [str(path) for path in files if not path.is_file()]
            continue
        files += [run.shapefile(kind) for kind in ("river_basins", "river_network")]
        files += [run.path("forcing_shape_path", "shapefiles/forcing") / run.settings.get(key, default)
                  for key, default in [("forcing_era5_shape_name", "ERA5_grid.shp"), ("forcing_emearth_shape_name", "EM_Earth_grid.shp")]]
        files += [raster_path(run, spec) for spec in GEOSPATIAL.values()]
        files.append(run.path("settings_summa_path", "settings/SUMMA") / run.settings["settings_summa_attributes"])
        files += [path for month in months for path in forcing_paths(run, month).values()]
        missing += [str(path) for path in files if not path.is_file()]
    if missing:
        raise FileNotFoundError("Missing required preprocessing products:\n" + "\n".join(missing))
    basemap = Path(__file__).parent / "assets/south_america_countries.geojson"
    if not basemap.is_file():
        raise FileNotFoundError(f"Bundled country basemap missing: {basemap}")
    output = args.output_dir or args.run_root / "visualization" / f"all_basins_{args.start_month}_{args.end_month}"
    output.mkdir(parents=True, exist_ok=True)
    if args.location_only:
        basins = [{"run": run, "catchment": gpd.read_file(run.shapefile("catchment")).to_crs(4326)} for run in runs]
        path = plot_location(basins, output, args.dpi)
        (output / "location_map_manifest.json").write_text(json.dumps({
            "run_root": str(args.run_root), "stations": args.stations, "figure": str(path),
            "basemap": "Natural Earth 110m Admin 0 Countries v5.1.2, public domain",
            "catchments": [str(run.shapefile("catchment")) for run in runs],
        }, indent=2) + "\n")
        print(f"DONE: location map for {len(basins)} catchments; output {output}", flush=True)
        return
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
    figures = [plot_location(basins, output, args.dpi), plot_catchments(basins, output, args.dpi), plot_grids(basins, output, args.dpi)]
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
