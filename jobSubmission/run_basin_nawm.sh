#!/bin/bash
#SBATCH --time=24:00:00
#SBATCH --mem=32G
#SBATCH --cpus-per-task=4
#SBATCH --output=/work/comphyd_lab/share/dataset_develop/camels_southAmer/NAWM-CWARHM/jobSubmission/logs/%x.out
# NAWM-CWARHM for ONE basin, all steps in order: forcing 1950-2019 + attributes.
# Usage: sbatch -J nawm_MX_11042 run_basin_nawm.sbatch MX_11042
# Steps that already have their output are skipped, so the job can be resubmitted after a failure.
set -euo pipefail
SITE=$1
R=/work/comphyd_lab/share/dataset_develop/camels_southAmer/NAWM-CWARHM
E=/work/comphyd_lab/users/nvasquez/envs/nwam
C=$R/0_control_files/control_${SITE}.txt
D=/work/comphyd_lab/share/dataset_develop/camels_southAmer/NAWM-CWARHM/outputs/domain_${SITE}
NPAR=4    # months processed at the same time (EM-Earth needs ~17 GB each)
export PATH=$E/bin:$PATH PYTHONNOUSERSITE=1 PROJ_DATA=$E/share/proj
unset PROJ_LIB LD_LIBRARY_PATH
PY=$E/bin/python
step() { echo; echo "######## $SITE | $1 | $(date '+%F %T')"; }
test -f $C || { echo "No control file: $C"; exit 1; }

step "1 domain shapefiles (Stage 00)"
if [ ! -f $D/shapefiles/catchment/${SITE}_catchment.shp ]; then
  cd $R/00_prepare_domain_shapefiles
  bash run_prepare_domain_shapefiles.sh $C
else echo "exists, skipped"; fi

step "2 forcing grids"
cd $R/3a_forcing/0_existing_forcing
[ -f $D/shapefiles/forcing/ERA5_grid.shp ] && echo "exists, skipped" || $PY 2_create_forcing_grids.py $C

step "3 first month + EASYMORE weights"
$PY 3_prepare_era5_forcing.py    $C 1950 1
$PY 1_prepare_emearth_forcing.py $C 1950 1
cd $R/4b_remapping/2_forcing
ls $D/shapefiles/catchment_intersection/with_forcing/ERA5/*remapping*.csv     >/dev/null 2>&1 && echo "ERA5 weights exist"     || $PY 1a_remap_ERA5.py $C
ls $D/shapefiles/catchment_intersection/with_forcing/EM_Earth/*remapping*.csv >/dev/null 2>&1 && echo "EM-Earth weights exist" || $PY 1b_remap_EM_Earth.py $C

step "4 forcing, all months 1950-2019 ($NPAR in parallel)"
one_month() {
  set -euo pipefail
  Y=$1; M=$2; YM=$(printf "%04d%02d" $Y $M)
  [ -f $D/forcing/4_SUMMA_input/NWAM_SUMMA_forcing_${YM}.nc ] && return 0
  L=$R/jobSubmission/logs/months_${SITE}; mkdir -p $L
  {
    cd $R/3a_forcing/0_existing_forcing
    $PY 3_prepare_era5_forcing.py    $C $Y $M
    $PY 1_prepare_emearth_forcing.py $C $Y $M
    cd $R/4b_remapping/2_forcing
    $PY 2a_remap_all_ERA5.py           $C $Y $M
    $PY 2b_remap_all_EM_Earth.py       $C $Y $M
    $PY 3_combine_forcing_for_SUMMA.py $C $Y $M
  } > $L/$YM.log 2>&1 && echo "ok   $YM" || { echo "FAIL $YM (see $L/$YM.log)"; return 1; }
}
export -f one_month; export SITE R C D PY
for Y in $(seq 1950 2019); do for M in $(seq 1 12); do echo $Y $M; done; done | xargs -P $NPAR -n 2 bash -c 'one_month "$@"' _
N=$(ls $D/forcing/4_SUMMA_input/NWAM_SUMMA_forcing_*.nc | wc -l)
echo "monthly forcing files: $N of 840"; [ $N -eq 840 ] || exit 1

step "5 concatenate forcing 1950-2019"
cd $R/3a_forcing/4_concat_summa_forcing
$PY concat_summa_forcing.py --control-file $C --start-year 1950 --start-month 1 --end-year 2019 --end-month 12

step "6 DEM, soil, MODIS rasters"
P=$R/3b_parameters
if [ ! -s $D/parameters/landclass/7_mode_land_class/land_classes.tif ]; then
  $PY  $P/MERIT_Hydro_DEM/0_link_existing_tiles.py $C
  bash $P/MERIT_Hydro_DEM/2_unpack/unpack_merit_hydro_dem.sh $C
  bash $P/MERIT_Hydro_DEM/3_create_vrt/make_merit_dem_vrt.sh $C
  bash $P/MERIT_Hydro_DEM/4_specify_subdomain/specify_subdomain.sh $C
  bash $P/MERIT_Hydro_DEM/5_convert_to_tif/convert_vrt_to_tif.sh $C
  $PY  $P/SOILGRIDS/2_extract_domain/extract_domain.py $C
  bash $P/MODIS_MCD12Q1_V6/2_create_vrt/make_vrt_per_year.sh $C
  bash $P/MODIS_MCD12Q1_V6/3_reproject_vrt/reproject_vrt.sh $C 2>&1 | grep -v "sinu: Invalid latitude"
  bash $P/MODIS_MCD12Q1_V6/4_specify_subdomain/specify_subdomain.sh $C
  bash $P/MODIS_MCD12Q1_V6/5_multiband_vrt/create_multiband_vrt.sh $C
  bash $P/MODIS_MCD12Q1_V6/6_convert_to_tif/convert_vrt_to_tif.sh $C
  $PY  $P/MODIS_MCD12Q1_V6/7_find_mode_land_class/find_mode_landclass.py $C
else echo "exists, skipped"; fi

step "7 DEM, soil, MODIS per HRU"
cd $R/4b_remapping/1_topo
$PY 1_find_HRU_elevation.py    $C
$PY 2_find_HRU_soil_classes.py $C
$PY 3_find_HRU_land_classes.py $C

step "8 SUMMA settings, forcing list, attributes.nc"
cd $R/5_model_input/SUMMA
$PY 1a_copy_base_settings/1_copy_base_settings.py $C
$PY 1c_forcing_file_list/1_create_forcing_file_list.py $C
cd 1f_attributes
$PY 1_initialize_attributes_nc.py $C
$PY 2a_insert_soilclass_from_hist_into_attributes.py $C
$PY 2b_insert_landclass_from_hist_into_attributes.py $C
$PY 2c_insert_elevation_into_attributes.py $C

step "9 SUMMA run files + mizuRoute"
cd $R/5_model_input/SUMMA
$PY 1b_file_manager/1_create_file_manager.py $C
$PY 1d_initial_conditions/1_create_coldState.py $C
$PY 1e_trial_parameters/1_create_trialParams.py $C
cd $R/5_model_input/mizuRoute
$PY 1a_copy_base_settings/1_copy_base_settings.py $C
$PY 1b_network_topology_file/1_create_network_topology_file.py $C
$PY 1d_control_file/1_create_control_file.py $C

step "DONE"
ls -l $D/forcing/5_SUMMA_input_concat/ $D/settings/SUMMA/ $D/settings/mizuRoute/
