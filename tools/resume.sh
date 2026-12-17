#!/bin/bash
set -eo pipefail
umask 077
repo=$(cd "$(dirname "$0")/.." && pwd)
v=${1:?private production directory required}
monitor=${2:?verified MuonEG manifest required}
if [[ ! -s "$monitor" ]]; then echo 'MuonEG verification pending. No submission.'; exit 2; fi
source "$v/setup.sh"
source "$MC_BASE/setup_lxplus.sh"
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
mkdir "$tmp/env"
echo "06eb35f82ba555a2af47330c2ff4f06c2b575f18a1f20018155d087b09a16855  $MC_BASE/environment.tar.gz" | sha256sum -c -
tar xzf "$MC_BASE/environment.tar.gz" -C "$tmp/env"
host_path=$PATH
source "$tmp/env/bin/activate"
conda-unpack
export PYTHONPATH="$repo" PYTHONDONTWRITEBYTECODE=1
PATH="$host_path" "$tmp/env/bin/python" "$repo/tools/resume.py" "$@"
