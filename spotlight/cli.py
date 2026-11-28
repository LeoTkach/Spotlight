"""
Command line for Spotlight, run from the repository root:

    python -m spotlight.cli doctor                 which capabilities work here, nothing secret printed
    python -m spotlight.cli run gof [--steps ...]  the pipeline on a test area (see case_studies.py)
    python -m spotlight.cli detect --date ...      the detector alone on one Sentinel-1 image
    python -m spotlight.cli map                    rebuild site/areas/index.json and site/index.html
    python -m spotlight.cli export                 write and validate public/ for publishing
"""

import importlib
import sys

COMMANDS = {
    "doctor": "spotlight.doctor",
    "run": "spotlight.case_studies",
    "detect": "spotlight.pipeline.detect",
    "map": "spotlight.pipeline.map_data",
    "export": "spotlight.export.publish",
}


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        print(__doc__.strip())
        sys.exit(2)
    name = sys.argv.pop(1)
    sys.argv[0] = f"python -m spotlight.cli {name}"
    importlib.import_module(COMMANDS[name]).main()


if __name__ == "__main__":
    main()
