"""Generate the source-checked Saturn sample without API credentials."""

from argparse import ArgumentParser
from pathlib import Path
from time import perf_counter

from . import production


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--language", choices=("en", "ta", "bilingual"), default="en")
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        parser.error("Choose an empty folder for the sample files.")
    brief = {
        "title": "Why do Saturn’s rings look solid?",
        "format": "short", "duration": 22, "language": args.language,
        "style": "cinematic", "niche": "astronomy", "sample": True,
    }
    total = perf_counter()
    for stage in production.STAGES:
        start = perf_counter()
        production.run_stage(stage, output, brief)
        print(f"{stage}: {perf_counter() - start:.2f}s", flush=True)
    print(f"Total: {perf_counter() - total:.2f}s")
    print(output / "final.mp4")


if __name__ == "__main__":
    main()
