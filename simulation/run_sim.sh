#!/usr/bin/env bash
# Simulated survey flight on the real FC (sim firmware). Results in results/<time>/
set -euo pipefail
cd "$(dirname "$0")"
OUT="results/$(date +%Y%m%d-%H%M%S)"
mkdir -p "$OUT"
# fresh start for every run (PC SITL restarts; the real FC would still be "in landing
# sequence" from the last flight). The reboot also puts the simulated plane back at SIM_OPOS_*.
"$HOME/silm-venv/bin/python" fc_params.py reboot | tee -a "$OUT/log.txt"
PYTHONUNBUFFERED=1 "$HOME/silm-venv/bin/python" hw_sim.py --fault none --trigger-seq half --out "$OUT" "$@" 2>&1 | tee -a "$OUT/log.txt"
