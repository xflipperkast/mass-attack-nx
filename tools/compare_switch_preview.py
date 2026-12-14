"""Compare Switch captures of the same automatic preview at stock clocks."""

import argparse
from math import ceil
from pathlib import Path


START, END = 7501, 12800
PERIOD = 12508
TICKS_PER_MS = 19200


def load_capture(path: Path) -> dict[int, list[int]]:
    """Read the 10-word text profiler records from a single preview."""
    data = {}
    with path.open(encoding="utf-8-sig") as src:
        for line in src:
            row = list(map(int, line.split()))
            if len(row) != 10 or row[1] <= 0:
                raise ValueError(f"{path} contains an invalid frame record")
            if not data:
                offset = (row[0] - 7400) // PERIOD * PERIOD
            frame = row[0] - offset
            if data and frame != previous + 1:
                raise ValueError(f"{path} has a discontinuity at {row[0]}")
            data[frame] = row
            previous = frame
    if START not in data or END not in data:
        raise ValueError(f"{path} does not cover the full preview")
    return data


def compare(reference: Path, captures: list[Path]) -> None:
    ref = load_capture(reference)
    window = range(START, END + 1)
    text = [k for k in window if ref[k][3]]
    heavy = [k for k in text if ref[k][3] > 3000]
    if not heavy:
        raise ValueError("The reference must contain heavy text frames")
    groups = {"preview": window, "text": text, "heavy": heavy,
              "opening": range(START, 7600), "exit": range(12751, END + 1)}
    for path in captures:
        rows = load_capture(path)
        changed = sum(bool(ref[k][3]) != bool(rows[k][3]) for k in window)
        print(f"{path.name}  changed text frame IDs = {changed}")
        print("group      frames     fps   p95_ms   p99_ms   >16.67   >33.33    >50")
        for name, ids in groups.items():
            ticks = sorted(rows[k][1] for k in ids)
            n = len(ticks)
            fps = n * TICKS_PER_MS * 1000 / sum(ticks)
            print(f"{name:10} {n:6} {fps:7.2f}", end="")
            for quantile in (.95, .99):
                print(f"{ticks[ceil(n * quantile) - 1] / TICKS_PER_MS:9.2f}", end="")
            for ms in (16.67, 33.33, 50):
                print(f"{sum(t > ms * TICKS_PER_MS for t in ticks):8}", end="")
            print()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path, help="Font capture defining text and heavy frame IDs")
    parser.add_argument("captures", nargs="+", type=Path)
    args = parser.parse_args()
    compare(args.reference, args.captures)
