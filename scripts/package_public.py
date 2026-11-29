"""Stage the explicitly public Pages files from the public checkout."""
import argparse
import json
import shutil
from pathlib import Path

from validate_market import validate

PUBLIC_FILES = (
    "index.html", "v3/index.html", "v3/assets/style.css", "v3/assets/app.js",
    "v3/assets/market.mjs", "v3/market_snapshot.json",
)


def package(root, output):
    for name in PUBLIC_FILES:
        source = root / name
        if not source.is_file() or source.resolve() != root.resolve() / name:
            raise ValueError(f"missing or linked public file: {name}")
    validate(json.loads((root / "v3/market_snapshot.json").read_text(encoding="utf-8")))
    output.mkdir()
    for name in PUBLIC_FILES:
        dest = output / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / name, dest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    package(Path(__file__).resolve().parents[1], args.output)
