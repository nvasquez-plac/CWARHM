#!/bin/bash
#SBATCH --job-name=sa_all_controls
#SBATCH --time=24:00:00
#SBATCH --mem=8G
#SBATCH --cpus-per-task=1
#SBATCH --output=sa_all_controls_%j.out

# Reads stations_with_cwarhm_exports.txt; prepares controls only (1980–2019).
set -euo pipefail
R=${NWAM_REPO:-/work/comphyd_lab/users/ingridpetry/CWARHM}
E=${NWAM_ENV_PREFIX:-/work/comphyd_lab/users/nvasquez/envs/nwam}
export PATH="$E/bin:$PATH" PYTHONNOUSERSITE=1 PROJ_DATA="$E/share/proj"
unset PROJ_LIB LD_LIBRARY_PATH
cd "$R"
"$E/bin/python" -u 00_prepare_domain_shapefiles/generate_SA_controls_from_station_list.py "$@"
