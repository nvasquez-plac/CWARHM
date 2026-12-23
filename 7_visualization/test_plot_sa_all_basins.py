"""Regression checks: unequal month lengths, units, grid coordinates, and HRU IDs.

Run with the NWAM Python: python 7_visualization/test_plot_sa_all_basins.py
"""

from contextlib import redirect_stdout
import io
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


if __name__ == "__main__":
    unittest.main()
