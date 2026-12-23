"""Regression checks: unequal month lengths, units, grid coordinates, and HRU IDs.

Run with the NWAM Python: python 7_visualization/test_plot_sa_all_basins.py
"""

from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np
import pandas as pd
import xarray as xr

from nwam_visualization import Run
from plot_sa_all_basins import WEATHER, aggregate_weather, expected_times, forcing_paths, month_range


class WeatherSummaryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        control = root / "control_AR_12206.txt"
        control.write_text(f"root_path | {root}\ndomain_name | AR_12206\ncatchment_shp_hruid | HRU_ID\nforcing_time_step_size | 3600\n")
        self.run = Run(control)
        self.catchment = pd.DataFrame({"HRU_ID": [2, 1]})
        self.months = ["200001", "200002"]
        self.base = {"pptrate": [1 / 3600, 2 / 3600], "airtemp": [10., 20.], "airpres": [90000., 100000.],
                     "spechum": [0.005, 0.01], "windspd": [2., 4.], "SWRadAtm": [100., 200.], "LWRadAtm": [300., 400.]}
        for month, multiple in zip(self.months, [1, 2]):
            times = expected_times(month, 3600).astype("datetime64[ns]")
            source = {"ERA5": {}, "EM_Earth": {}}
            final = {"hruId": ("hru", [1, 2])}
            for variable, spec in WEATHER.items():
                values = np.asarray(self.base[variable]) * (1 if variable == "airpres" else multiple)
                if variable == "airtemp":
                    values += 273.15
                final[variable] = (("time", "hru"), np.tile(values, (len(times), 1)))
                source[spec[0]][variable] = (("time", "lat", "lon"), np.tile(values, (len(times), 2, 1)))
            paths = forcing_paths(self.run, month)
            for product, data in source.items():
                paths[product].parent.mkdir(parents=True, exist_ok=True)
                xr.Dataset(data, coords={"time": times, "lat": [-33.75, -33.25], "lon": [-69.75, -69.25]}).to_netcdf(paths[product])
            paths["SUMMA"].parent.mkdir(parents=True, exist_ok=True)
            xr.Dataset(final, coords={"time": times}).to_netcdf(paths["SUMMA"])

    def aggregate(self):
        with redirect_stdout(io.StringIO()):
            return aggregate_weather(self.run, self.catchment, self.months)

    def replace_dataset(self, path, transform):
        with xr.open_dataset(path) as ds:
            data = ds.load()
        transform(data).to_netcdf(path, mode="w")

    def test_units_weighted_means_and_reordered_hrus(self):
        totals, count = self.aggregate()
        self.assertEqual(count, (31 + 29) * 24)
        weighted = (31 + 29 * 2) / (31 + 29)
        np.testing.assert_allclose(totals["pptrate"]["hru"], [4272, 2136])
        np.testing.assert_allclose(totals["airtemp"]["hru"], np.array([20., 10.]) * weighted)
        np.testing.assert_allclose(totals["airpres"]["hru"], [100., 90.])
        np.testing.assert_allclose(totals["spechum"]["hru"], np.array([10., 5.]) * weighted)
        for variable in ["windspd", "SWRadAtm", "LWRadAtm"]:
            np.testing.assert_allclose(totals[variable]["hru"], np.array(self.base[variable])[::-1] * weighted)
        self.assertEqual(set(totals), set(WEATHER))

    def test_missing_hours_rejected(self):
        path = forcing_paths(self.run, "200002")["ERA5"]
        self.replace_dataset(path, lambda ds: ds.isel(time=slice(1, None)))
        with self.assertRaisesRegex(ValueError, "timestamps"):
            self.aggregate()

    def test_changed_source_grid_rejected(self):
        path = forcing_paths(self.run, "200002")["EM_Earth"]
        self.replace_dataset(path, lambda ds: ds.assign_coords(lon=ds.lon + 0.01))
        with self.assertRaises(ValueError):
            self.aggregate()

    def test_wrong_hrus_rejected(self):
        path = forcing_paths(self.run, "200002")["SUMMA"]
        self.replace_dataset(path, lambda ds: ds.assign(hruId=("hru", [1, 3])))
        with self.assertRaisesRegex(ValueError, "HRU IDs"):
            self.aggregate()

    def test_nonfinite_final_forcing_rejected(self):
        path = forcing_paths(self.run, "200002")["SUMMA"]
        self.replace_dataset(path, lambda ds: ds.assign(airtemp=ds.airtemp * np.nan))
        with self.assertRaisesRegex(ValueError, "non-finite SUMMA airtemp"):
            self.aggregate()

    def test_month_ranges(self):
        self.assertEqual(month_range("200012", "200102"), ["200012", "200101", "200102"])
        for start, end in [("200013", "200101"), ("200102", "200101"), ("20001", "200101")]:
            with self.assertRaises(ValueError):
                month_range(start, end)


class LocationMapTests(unittest.TestCase):
    def test_french_guiana_retained_in_basemap(self):
        from shapely.geometry import Point, shape

        data = json.loads((Path(__file__).parent / "assets/south_america_countries.geojson").read_text())
        guiana = [feature for feature in data["features"] if feature["properties"]["name"] == "French Guiana"]
        self.assertEqual(len(guiana), 1)
        self.assertTrue(shape(guiana[0]["geometry"]).covers(Point(-53.2, 4.0)))

    def test_location_only_reads_six_shapes_without_weather_or_parameters(self):
        import geopandas as gpd
        import matplotlib
        import pyproj
        from shapely.geometry import box
        from unittest.mock import patch
        import plot_sa_all_basins as plots

        matplotlib.use("Agg")
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            prefix = root / "environment"
            (prefix / "share").mkdir(parents=True)
            (prefix / "share/proj").symlink_to(pyproj.datadir.get_data_dir(), target_is_directory=True)
            # Synthetic fixture positions; production locations always come from shapefiles.
            centers = [(-68., -35.), (-63., -9.), (-70.2, -33.3), (-74., 5.), (-53.2, 4.), (-69.5, -15.)]
            for site, (lon, lat) in zip(plots.STATIONS, centers):
                domain = root / f"domain_{site}"
                controls = domain / "_job_controls"
                controls.mkdir(parents=True)
                shapes = domain / "shapefiles/catchment"
                shapes.mkdir(parents=True)
                name = f"{site}_catchment.shp"
                gpd.GeoDataFrame({"HRU_ID": [1]}, geometry=[box(lon - .1, lat - .1, lon + .1, lat + .1)], crs=4326).to_file(shapes / name)
                (controls / f"control_{site}.txt").write_text(f"root_path | {root}\ndomain_name | {site}\ncatchment_shp_name | {name}\n")
            output = root / "figures"
            output.mkdir()
            existing_manifest = output / "figure_manifest.json"
            existing_manifest.write_text('{"previous_figures": true}\n')
            original_save = plots.save

            def checked_save(figure, path, dpi):
                self.assertEqual(len(figure.axes), 7)
                expected = [f"{index + 1}. {site}" for index, site in enumerate(plots.STATIONS)]
                self.assertEqual([ax.get_title() for ax in figure.axes[1:]], expected)
                self.assertEqual([text.get_text() for text in figure.axes[0].get_legend().get_texts()], expected)
                original_save(figure, path, dpi)

            argv = ["plot_sa_all_basins.py", "--run-root", str(root), "--env-prefix", str(prefix),
                    "--output-dir", str(output), "--location-only", "--dpi", "40"]
            with patch("sys.argv", argv), patch.object(plots, "save", side_effect=checked_save), redirect_stdout(io.StringIO()):
                plots.main()
            self.assertGreater((output / "south_america_catchment_locations.png").stat().st_size, 1000)
            self.assertEqual(json.loads(existing_manifest.read_text()), {"previous_figures": True})
            self.assertEqual(json.loads((output / "location_map_manifest.json").read_text())["stations"], plots.STATIONS)


if __name__ == "__main__":
    unittest.main()
