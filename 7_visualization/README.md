# All six SA catchments in each figure

From the repository root on ARC, submit:

```bash
sbatch jobSubmission/plot_SA_all_basins.sh
```

This runs `plot_sa_all_basins.py` using the shared NWAM environment. Defaults are
job `52273818`, all six SA test stations, and the full January 2000–December 2001
period. No Jupyter session is needed. The script requires completed preprocessing
products for every selected station and month.

It saves **13 PNGs**: a South America locator map plus 12 comparison figures.
The comparison figures each have six rows (one per catchment) and two columns:
catchments/rivers, ERA5/EM-Earth grids, three geospatial raster/HRU comparisons,
and seven meteorological source-grid/SUMMA-ready HRU comparisons.
Each meteorological or geospatial variable uses one color scale across all six
catchments.

| Meteorological figure | Period summary and displayed units |
| --- | --- |
| `met_pptrate.png` | Total precipitation, mm |
| `met_airtemp.png` | Mean air temperature, °C |
| `met_airpres.png` | Mean air pressure, kPa |
| `met_spechum.png` | Mean specific humidity, g/kg |
| `met_windspd.png` | Mean wind speed, m/s |
| `met_SWRadAtm.png` | Mean downward shortwave radiation, W/m² |
| `met_LWRadAtm.png` | Mean downward longwave radiation, W/m² |

Precipitation rates are integrated over all hourly steps. Other meteorological
means are weighted by time steps, so unequal month lengths are handled correctly.
HRU data are joined by ID; the script rejects missing/shifted time steps, changing
source-grid coordinates, and non-finite final SUMMA forcing. Missing source values
are preserved rather than filled by the plotting script. A JSON manifest records
the controls, period, HRU counts, displayed units/ranges, and generated PNGs.

Default output:
`outputs/v02_test/runs/job_52273818/visualization/all_basins_200001_200112/`

The locator map, `south_america_catchment_locations.png`, outlines the catchments
on a continental country basemap and includes six enlarged basin panels with HRU
boundaries. Colors and numbers connect each location, detail panel, and station
ID. Markers identify interior points of the polygons. The bundled public-domain
Natural Earth basemap includes French Guiana and needs no runtime internet
connection; source and license details are in [assets/README.md](assets/README.md).

To create **only the location map**, using the job's controls and prepared
catchment shapefiles without reading meteorological or parameter products:

```bash
sbatch jobSubmission/plot_SA_all_basins.sh --location-only
```

This adds a `location_map_manifest.json` and preserves the previous full plotting
manifest. The full plotting job also includes the locator map automatically.

For just January 2000:

```bash
sbatch jobSubmission/plot_SA_all_basins.sh --start-month 200001 --end-month 200001
```

Use `--run-root /path/to/job_FOLDER`, `--stations ID1 ID2`, or `--output-dir /path`
to override the defaults. The existing `NWAM_REPO` and `NWAM_ENV_PREFIX`
environment variables configure the batch launcher. Direct invocation is also
supported: `python 7_visualization/plot_sa_all_basins.py --help`.

Regression checks: `python 7_visualization/test_plot_sa_all_basins.py`.

# SA preprocessing test notebooks

These notebooks are configured for the successful ARC run `52273818`, station
`AR_12206`, using `/work/comphyd_lab/users/ingridpetry/CWARHM`.

| Notebook | Figure |
| --- | --- |
| `SA_1_catchments_and_rivers.ipynb` | Prepared HRUs, GRUs, routing basins, and rivers |
| `SA_2_forcing_grids.ipynb` | Actual ERA5 and EM-Earth grid polygons and domain bounding box |
| `SA_3_precipitation_grid_vs_HRU.ipynb` | Accumulated January 2000 precipitation before and after remapping |
| `SA_5_geospatial_parameters.ipynb` | Domain rasters and SUMMA HRU elevation, soil, and land-cover attributes |

In JupyterLab, select the **NWAM** kernel and use **Restart Kernel and Run All
Cells**. Each notebook sets PROJ before importing geospatial libraries and reads
the job's `_job_controls` file. Figures are saved under that domain's
`visualization/` folder. To change station, job, or month, edit `SITE`, `RUN_ID`, or
`MONTH` in the first code cell. The preparation job must have finished for that
station. `NWAM_REPO` can override the repository directory.

These notebooks inspect preprocessing products. The original simulation plots
below require SUMMA/mizuRoute simulation results.


# Visualization scripts
Scripts to produce the plots included in the paper "Community Workflows to Advance Reproducibility in Hydrologic Modeling: Separating model-agnostic and model-specific configuration steps in applications of large-domain hydrologic models". Brief description of each file is given below.


## 1. Graphic representation of SUMMA and mizuRoute shapefiles and associated terminology
- File: `1_mizuRoute_and_summa_shapefile.ipynb`
- Paper: Figure A1
- Description: Overview figure of SUMMA GRUs and HRUs on one side, and mizuRoute routing basins and river network on the other.


## 2. Graphic representation of forcing grid
- File: `2_ERA5_download_coordinates_and_catchment_shapefile.ipynb`
- Paper: Figure A5
- Description: Figure used to check if conversion of bounding box found in `control_active.txt` to ERA5 download coordinates works as it should. Also visualizes our assumption that ERA5 point data is representative for a grid cell.


## 3. Visualization of remapping of gridded forcing data to catchment polygons
- File: `3_forcing_grid_vs_catchment_averaged.ipynb`
- Paper: Figure A6
- Description: Figure showing an example of gridded forcing data (1 variable, 1 timestep) and the outcome of remapping this gridded data onto catchment polygons through weighted averaging. 


## 4. Visualization of temperature lapse rate application
- File: `4_temperature_lapse_rates.ipynb`
- Paper: Figure A7
- Description: Four-part figure showing (a) mean subbasin and forcing grid elevation; (b) temperature lapse rates based on the weighted difference between forcing grid and subbasin elevations; &#40;c) example of subbasin-averaged temperature forcing data before lapse rates are applied; (d) example of subbasin-averaged temperature forcing data after lapse rates are applied.


## 5. Visualization of remapping of geospatial parameter fields to catchment polygons
- File: `5_geospatial_parameters_to_model_elements.ipynb`
- Paper: Figure A8
- Description: Figure showing the three geospatial rasters (dem, soil classes, land classes) and the outcome of remapping this gridded data onto catchment polygons. Elevation data are remapped as a catchment-averaged value, land and soil classes are remapped as a majority value per catchment. 


## 6. Visualization of simulated variables on continental scale
- File: `6_SWE_SM_ET_Q_per_GRU.ipynb`
- Paper: Figure 5
- Description: Figure showing statistics calculated from SUMMA and mizuRoute simulations plotted for each subbasin and river reach in the North America domain. A HydroLAKES lake mask is plotted on top. Statistics were calculated and saved using the script `SUMMA_timeseries_to_statistics_parallel.py` found in the repository folder `./CWARHM/0_tools`. HydroLAKES v10 were downloaded on 2021-11-03 from: https://data.hydrosheds.org/file/hydrolakes/HydroLAKES_polys_v10_shp.zip. HydroLAKES main page: https://www.hydrosheds.org/products/hydrolakes


## 7. Visualization of simulated variables on local scale
- File: `7_SWE_and_streamflow_per_HRY.ipynb`
- Paper: Figure 6
- Description: Figure showing statistics calculated from SUMMA and mizuRoute simulations for each subbasin and river reach in a single plot, side-by-side with a plot of subbasin elevations for comparison purposes. Directly uses SUMMA and mizuRoute simulation outputs without any intermediate scripts (like the continental and global plotting code does).


## 8. Visualization of simulated variables on global scale
- Files: `8a_global_sims_to_stats.sh`, `8b_reproject_shapefiles.py`, `8c_global_summa_mean_ET.py`, `8d_global_summa_mean_Q.py`, `8e_global_mizuRoute_mean_IRF.py`
- Paper: Figure 4
- Description: Figure showing statistics calculated from SUMMA and mizuRoute simulations, plotted for each subbasin and river reach globally. A HydroLAKES lake mask is plotted on top (see header 6 for details). Due to the computational effort involved this procedure is split into multiple individual files. Simulation statistics were calculated and saved separately with script `8a_*`. Shapefiles were reprojected from EPSG:4326 (regular lat/lon) to ESRI:54030 (World Robinson) using script `8b_*`. Files `8c_*`, `8d_*` and `8e_*` contain the actual plotting code for global evapotranspiration simulations (SUMMA), global runoff simulations (SUMMA) and global streamflow simulations (mizuRoute) respectively. These three individual files were merged manually into a single one.



