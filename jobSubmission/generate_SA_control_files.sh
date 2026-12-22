#!/bin/bash
#SBATCH --job-name=sa_controls
#SBATCH --time=00:30:00
#SBATCH --mem=4G
#SBATCH --cpus-per-task=1
#SBATCH --output=sa_controls_%j.out

# Submit from jobSubmission with: sbatch generate_SA_control_files.sh
set -euo pipefail

REPO_ROOT=${NWAM_REPO:-/work/comphyd_lab/users/ingridpetry/CWARHM}
cd "$REPO_ROOT/jobSubmission"

module load conda/base
CONDA_BASE_PATH=$(conda info --base)
source "$CONDA_BASE_PATH/etc/profile.d/conda.sh"
conda activate /work/comphyd_lab/users/nvasquez/envs/nwam

python ../00_prepare_domain_shapefiles/0_generate_multibasin_control_files.py \
  --csv ../0_control_files/CAMELS_SA_control_file_inputs_test.csv \
  --template ../0_control_files/control_CAMELS_SA_template.txt \
  --emearth-precip prcp
