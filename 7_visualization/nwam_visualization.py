"""Shared setup and data checks for the SA preprocessing notebooks."""

import os
from pathlib import Path


def configure_proj(directory):
    """Set PROJ before importing the geospatial libraries in a notebook."""
    directory = Path(directory)
    if not (directory / "proj.db").is_file():
        raise FileNotFoundError(f"PROJ database not found: {directory / 'proj.db'}")
    os.environ["PROJ_DATA"] = str(directory)
    os.environ.pop("PROJ_LIB", None)
    import pyproj

    pyproj.datadir.set_data_dir(directory)
    pyproj.CRS.from_epsg(4326)


class Run:
    """Read one job's control and locate its prepared products."""

    def __init__(self, control_file):
        self.control_file = Path(control_file)
        self.settings = {}
        for line in self.control_file.read_text().splitlines():
            if line.lstrip().startswith("#") or "|" not in line:
                continue
            key, value = line.split("|", 1)
            self.settings[key.strip()] = value.split("#", 1)[0].strip()
        self.site = self.settings["domain_name"]
        self.domain = Path(self.settings["root_path"]) / f"domain_{self.site}"
        self.figures = self.path("visualization_folder", "visualization")
        self.figures.mkdir(parents=True, exist_ok=True)

    def path(self, setting, default):
        value = self.settings.get(setting, "default")
        return self.domain / default if value == "default" else Path(value)

    def shapefile(self, kind):
        # The controls retain the delineation source paths; display job products.
        if kind == "catchment":
            folder, key = "catchment", "catchment_shp_name"
        elif kind == "river_network":
            folder, key = "river_network", "river_network_shp_name"
        elif kind == "river_basins":
            folder, key = "river_basins", "river_basin_shp_name"
            if self.settings["river_basin_needs_remap"].lower() == "no":
                folder = "catchment"
        else:
            raise ValueError(f"Unknown shapefile kind: {kind}")
        return self.domain / "shapefiles" / folder / self.settings[key]


def remapped_file(directory, case_name, source):
    """Accept EASYMORE's source-basename and first-timestamp filenames."""
    import xarray as xr

    directory, source = Path(directory), Path(source)
    basename = directory / f"{case_name}_remapped_{source.name}"
    if basename.is_file():
        return basename
    with xr.open_dataset(source) as ds:
        timestamp = str(ds["time"].values[0])[:19].replace("T", "-").replace(":", "-")
    dated = directory / f"{case_name}_remapped_{timestamp}.nc"
    if not dated.is_file():
        raise FileNotFoundError(f"No remapped forcing file found. Checked:\n{basename}\n{dated}")
    return dated


def values_by_hru(dataset, values, target_ids):
    """Match values by HRU ID rather than relying on row order."""
    import numpy as np
    import pandas as pd

    ids = np.asarray(dataset["hruId"].values, dtype="int64")
    targets = np.asarray(target_ids, dtype="int64")
    data = np.asarray(values.transpose("hru").values)
    if len(np.unique(ids)) != len(ids) or len(np.unique(targets)) != len(targets):
        raise ValueError("Duplicate HRU IDs in the dataset or catchment shapefile")
    if set(ids) != set(targets):
        raise ValueError("Dataset and prepared catchment contain different HRU IDs")
    return pd.Series(data, index=ids).reindex(targets).to_numpy()


def precipitation_totals(source, remapped, seconds):
    """Integrate prepared kg m-2 s-1 rates to mm over the selected month."""
    import numpy as np

    times = source["time"].values
    if len(times) == 0 or not np.array_equal(times, remapped["time"].values):
        raise ValueError("Source and remapped forcing timestamps differ or are empty")
    expected_step = np.timedelta64(int(seconds), "s")
    if len(times) > 1 and not np.all(np.diff(times) == expected_step):
        raise ValueError("Forcing timestamps do not match forcing_time_step_size")
    source_total = source["pptrate"].sum("time", skipna=False).load() * seconds
    hru_total = remapped["pptrate"].sum("time", skipna=False).load() * seconds
    return source_total, hru_total


def raster_panel(ax, filename, catchment, cmap, vmin, vmax, categorical=False):
    """Display a domain raster at bounded resolution in its own CRS."""
    import rasterio
    from rasterio.enums import Resampling
    from rasterio.plot import show

    with rasterio.open(filename) as raster:
        scale = max(1, raster.width / 1200, raster.height / 1200)
        height, width = max(1, round(raster.height / scale)), max(1, round(raster.width / scale))
        image = raster.read(
            1, masked=True, out_shape=(height, width),
            resampling=Resampling.nearest if categorical else Resampling.bilinear,
        )
        transform = raster.transform * raster.transform.scale(
            raster.width / width, raster.height / height,
        )
        show(image, transform=transform, ax=ax, cmap=cmap, vmin=vmin, vmax=vmax)
        catchment.to_crs(raster.crs).boundary.plot(ax=ax, color="black", linewidth=0.4)


def save_figure(figure, filename):
    figure.savefig(filename, dpi=180, bbox_inches="tight")
    print(f"Saved: {filename}")
