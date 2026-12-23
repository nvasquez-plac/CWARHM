#!/bin/bash
#SBATCH --job-name=sa_plots
#SBATCH --time=02:00:00
#SBATCH --mem=8G
#SBATCH --cpus-per-task=1
#SBATCH --output=sa_plots_%j.out

# Submit from the repository root: sbatch jobSubmission/plot_SA_all_basins.sh
set -euo pipefail
R=${NWAM_REPO:-/work/comphyd_lab/users/ingridpetry/CWARHM}
E=${NWAM_ENV_PREFIX:-/work/comphyd_lab/users/nvasquez/envs/nwam}
export PATH="$E/bin:$PATH" PYTHONNOUSERSITE=1 PROJ_DATA="$E/share/proj" MPLBACKEND=Agg
unset PROJ_LIB LD_LIBRARY_PATH
cd "$R"
"$E/bin/python" -u 7_visualization/plot_sa_all_basins.py --env-prefix "$E" "$@"
