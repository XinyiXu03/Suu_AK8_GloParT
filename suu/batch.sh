#!/bin/bash
set -eo pipefail
umask 077
echo '{"status":"failed","phase":"bootstrap"}' > report.json
printf '%s  payload.zip\n%s  environment.tar.gz\n' "$2" "$3" | sha256sum --check --status
unset PYTHONPATH PYTHONHOME LD_PRELOAD
export PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
export X509_CERT_DIR=/cvmfs/grid.cern.ch/etc/grid-security/certificates
mkdir runtime
tar xzf environment.tar.gz -C runtime
source runtime/bin/activate
conda-unpack
python -m zipfile -e payload.zip .
python -m suu.jobs "$1"

