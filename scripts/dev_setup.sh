#!/usr/bin/env bash
# Fresh-machine developer setup for Data Compass.
# Usage: bash scripts/dev_setup.sh
set -euo pipefail

cd "$(dirname "$0")/.."

python3 -m venv .venv
# shellcheck disable=SC1091
source .venv/bin/activate

pip install --upgrade pip
pip install -e ".[dev]"

echo
echo "Setup complete. Try:"
echo "  data-compass version"
echo "  python -m unittest discover -s tests"
echo "  python scripts/verify_portability.py"
