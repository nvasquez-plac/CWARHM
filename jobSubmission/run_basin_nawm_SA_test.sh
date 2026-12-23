#!/bin/bash
#SBATCH --time=24:00:00
#SBATCH --mem=32G
#SBATCH --cpus-per-task=4
#SBATCH --output=nawm_SA_test_%A_%a.out
# Distributed NAWM-CWARHM source workflow for the six SA test stations.
# One station: sbatch jobSubmission/run_basin_nawm_SA_test.sh CL_05722002
# All six: sbatch --array=0-5%1 jobSubmission/run_basin_nawm_SA_test.sh
# SA test period: 2000-2001. Every submission creates fresh products.
set -euo pipefail
STATIONS=(AR_12206 BR_14310000 CL_05722002 CO_51027020 GF_9104000101 PE_1178)
if [[ $# -eq 1 ]]; then
  SITE=$1
elif [[ $# -eq 0 && "${SLURM_ARRAY_TASK_ID:-}" =~ ^[0-9]+$ ]]; then
  (( SLURM_ARRAY_TASK_ID < ${#STATIONS[@]} )) || { echo "Station index out of range" >&2; exit 1; }
  SITE=${STATIONS[$SLURM_ARRAY_TASK_ID]}
else
  echo "Supply a station ID, or submit with --array=0-5%1" >&2
  exit 1
fi
[[ "$SITE" =~ ^[A-Za-z0-9_-]+$ ]] || { echo "Invalid station ID" >&2; exit 1; }
R=${NWAM_REPO:-/work/comphyd_lab/users/ingridpetry/CWARHM}
E=${NWAM_ENV_PREFIX:-/work/comphyd_lab/users/nvasquez/envs/nwam}
C=$R/0_control_files/control_${SITE}.txt
NPAR=4    # months processed at the same time (EM-Earth needs ~17 GB each)
export PATH=$E/bin:$PATH PYTHONNOUSERSITE=1 PROJ_DATA=$E/share/proj
unset PROJ_LIB LD_LIBRARY_PATH
PY=$E/bin/python
step() { echo; echo "######## $SITE | $1 | $(date '+%F %T')"; }
test -f "$C" || { echo "No control file: $C"; exit 1; }
export NWAM_MERIT_ARCHIVE=/work/comphyd_lab/data/geospatial-data/MERIT-Hydro/elv
RUN_ID=${SLURM_ARRAY_JOB_ID:-${SLURM_JOB_ID:-manual_$(date -u '+%Y%m%dT%H%M%SZ')_$$}}
# Preserve source controls and today's products by rebasing a working control.
CONFIG=$("$PY" - "$C" "$SITE" "$RUN_ID" <<'CONTROL_PY'
from pathlib import Path
import sys
source = Path(sys.argv[1])
text = source.read_text()
settings = {}
for line in text.splitlines():
    if not line.lstrip().startswith('#') and '|' in line:
        key, value = line.split('|', 1)
        settings[key.strip()] = value.split('#', 1)[0].strip()
if settings['domain_name'] != sys.argv[2]:
    raise SystemExit('Station ID does not match control domain_name')
# Apply the test period even when the base controls still contain older dates.
first, last = 2000, 2001
original_root = Path(settings['root_path'])
if not original_root.is_absolute():
    raise SystemExit('root_path must be absolute')
old_domain = str(original_root / f"domain_{settings['domain_name']}")
root = original_root / 'runs' / f'job_{sys.argv[3]}'
domain = root / f"domain_{settings['domain_name']}"
source_paths = {'catchment_shp_path', 'river_network_shp_path', 'river_basin_shp_path',
                'forcing_era5_path', 'forcing_emearth_path', 'parameter_soil_raw_path',
                'parameter_land_raw_path'}
output = []
for line in text.splitlines(keepends=True):
    if not line.lstrip().startswith('#') and '|' in line:
        left, right = line.split('|', 1)
        key, value = left.strip(), right.split('#', 1)[0].strip()
        new_value = None
        if key == 'root_path':
            new_value = str(root)
        elif key == 'forcing_raw_time':
            new_value = f'{first},{last}'
        elif key == 'experiment_time_start':
            new_value = f'{first}-01-01 00:00'
        elif key == 'experiment_time_end':
            new_value = f'{last}-12-31 23:00'
        elif key == 'river_basin_shp_name' and settings['river_basin_needs_remap'] == 'no':
            # Stage 00 prepares the routing attributes on the catchment polygons.
            new_value = settings['catchment_shp_name']
        elif key not in source_paths and (value == old_domain or value.startswith(old_domain + '/')):
            new_value = str(domain) + value[len(old_domain):]
        if new_value is not None:
            comment = ' #' + right.split('#', 1)[1].rstrip('\r\n') if '#' in right else ''
            line = left + '| ' + new_value + comment + '\n'
    output.append(line)
domain.mkdir(parents=True, exist_ok=False)
log = domain / '_job_controls'
log.mkdir()
working = log / source.name
working.write_text(''.join(output))
print(working)
print(domain)
print(first)
print(last)
CONTROL_PY
)
SETTINGS=()
while IFS= read -r value; do SETTINGS+=("$value"); done <<< "$CONFIG"
C=${SETTINGS[0]}
D=${SETTINGS[1]}
START_YEAR=${SETTINGS[2]}
END_YEAR=${SETTINGS[3]}
EXPECTED_MONTHS=$(( (END_YEAR - START_YEAR + 1) * 12 ))
step "base control $C; $START_YEAR-$END_YEAR; fresh output $D"

step "1 domain shapefiles (Stage 00)"
if [ ! -f $D/shapefiles/catchment/${SITE}_catchment.shp ]; then
  cd $R/00_prepare_domain_shapefiles
  "$PY" 1_prepare_river_network.py "$C"
  "$PY" 2_prepare_catchment.py "$C"
  "$PY" 3_report_control_values.py "$C"
else echo "exists, skipped"; fi

step "2 forcing grids"
cd $R/3a_forcing/0_existing_forcing
[ -f $D/shapefiles/forcing/ERA5_grid.shp ] && echo "exists, skipped" || $PY 2_create_forcing_grids.py $C

step "3 first month + EASYMORE weights"
$PY 3_prepare_era5_forcing.py    $C "$START_YEAR" 1
$PY 1_prepare_emearth_forcing.py $C "$START_YEAR" 1
cd $R/4b_remapping/2_forcing
ls $D/shapefiles/catchment_intersection/with_forcing/ERA5/*remapping*.csv     >/dev/null 2>&1 && echo "ERA5 weights exist"     || $PY 1a_remap_ERA5.py $C
ls $D/shapefiles/catchment_intersection/with_forcing/EM_Earth/*remapping*.csv >/dev/null 2>&1 && echo "EM-Earth weights exist" || $PY 1b_remap_EM_Earth.py $C

step "4 forcing, all months $START_YEAR-$END_YEAR ($NPAR in parallel)"
one_month() {
  set -euo pipefail
  Y=$1; M=$2; YM=$(printf "%04d%02d" $Y $M)
  [ -f $D/forcing/4_SUMMA_input/NWAM_SUMMA_forcing_${YM}.nc ] && return 0
  L=$D/_workflow_log/months; mkdir -p "$L"
  (
    set -euo pipefail
    cd $R/3a_forcing/0_existing_forcing
    $PY 3_prepare_era5_forcing.py    $C $Y $M
    $PY 1_prepare_emearth_forcing.py $C $Y $M
    cd $R/4b_remapping/2_forcing
    $PY 2a_remap_all_ERA5.py           $C $Y $M
    $PY 2b_remap_all_EM_Earth.py       $C $Y $M
    $PY 3_combine_forcing_for_SUMMA.py $C $Y $M
  ) > "$L/$YM.log" 2>&1
  echo "ok   $YM"
}
# Check preparation, remapping, and combination before launching every month.
step "check first complete forcing month"
export -f one_month; export SITE R C D PY
if ! bash -c 'one_month "$@"' _ "$START_YEAR" 1; then
  echo "First forcing month failed; see $D/_workflow_log/months/${START_YEAR}01.log" >&2
  tail -n 80 "$D/_workflow_log/months/${START_YEAR}01.log" >&2
  exit 1
fi
for Y in $(seq "$START_YEAR" "$END_YEAR"); do for M in $(seq 1 12); do echo $Y $M; done; done | xargs -P $NPAR -n 2 bash -c 'one_month "$@"' _
N=$(ls $D/forcing/4_SUMMA_input/NWAM_SUMMA_forcing_*.nc | wc -l)
echo "monthly forcing files: $N of $EXPECTED_MONTHS"; [ "$N" -eq "$EXPECTED_MONTHS" ] || exit 1

step "5 concatenate forcing $START_YEAR-$END_YEAR"
cd $R/3a_forcing/4_concat_summa_forcing
$PY concat_summa_forcing.py --control-file $C --start-year "$START_YEAR" --start-month 1 --end-year "$END_YEAR" --end-month 12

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
  bash $P/MODIS_MCD12Q1_V6/3_reproject_vrt/reproject_vrt.sh $C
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
