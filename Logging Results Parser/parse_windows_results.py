import csv
from datetime import datetime
from pathlib import Path
from statistics import mean

ROOT = Path(__file__).resolve().parent.parent
INPUT_DIR = ROOT / "Test Results Windows"
OUTPUT_FILE = Path(__file__).resolve().parent / "results" / "windows_summary.csv"
FIRST_BITS = 1024
SUMMARY_FIELDS = [
    "scope",
    "modality",
    "state",
    "files",
    "rng_values",
    "total_bits",
    "avg_first_1024_seconds",
    "avg_first_1024_seconds_per_bit",
    "avg_all_bits_seconds",
    "avg_all_bits_seconds_per_bit",
    "avg_cpu_percent_of_one_core",
    "avg_memory_rss_bytes",
]


def elapsed_seconds(start, end):
    return (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds()


def read_run(path):
    start_timestamp = None
    first_value_timestamp = None
    first_1024_timestamp = None
    last_value_timestamp = None
    bits_seen = 0
    total_bits = 0
    rng_values = 0
    cpu_total = 0.0
    cpu_count = 0
    memory_total = 0
    memory_count = 0

    with path.open("r", encoding="utf-8-sig", newline="") as csv_file:
        for row in csv.DictReader(csv_file):
            event = row["event"]
            if event == "capture_active" and start_timestamp is None:
                start_timestamp = row["timestamp"]
            if event != "rng_value":
                continue

            timestamp = row["timestamp"]
            if first_value_timestamp is None:
                first_value_timestamp = timestamp
            last_value_timestamp = timestamp
            rng_values += 1

            bit_width = int(row["bit_width"] or 0)
            total_bits += bit_width
            bits_seen += bit_width
            if first_1024_timestamp is None and bits_seen >= FIRST_BITS:
                first_1024_timestamp = timestamp

            if row["process_cpu_percent_of_one_core"]:
                cpu_total += float(row["process_cpu_percent_of_one_core"])
                cpu_count += 1
            if row["process_memory_rss_bytes"]:
                memory_total += int(row["process_memory_rss_bytes"])
                memory_count += 1

    if not rng_values:
        raise ValueError("No rng_value rows found in {}".format(path))

    start_timestamp = start_timestamp or first_value_timestamp
    run = {
        "rng_values": rng_values,
        "total_bits": total_bits,
        "cpu_total": cpu_total,
        "cpu_count": cpu_count,
        "memory_total": memory_total,
        "memory_count": memory_count,
        "avg_cpu_percent_of_one_core": cpu_total / cpu_count if cpu_count else None,
        "avg_memory_rss_bytes": memory_total / memory_count if memory_count else None,
        "first_1024_seconds": (
            elapsed_seconds(start_timestamp, first_1024_timestamp)
            if first_1024_timestamp
            else None
        ),
        "all_bits_seconds": elapsed_seconds(start_timestamp, last_value_timestamp),
    }
    if run["first_1024_seconds"] is not None:
        run["first_1024_seconds_per_bit"] = run["first_1024_seconds"] / FIRST_BITS
    else:
        run["first_1024_seconds_per_bit"] = None
    run["all_bits_seconds_per_bit"] = run["all_bits_seconds"] / total_bits
    return run


def scenario_from_path(path):
    parts = path.stem.lower().split("_")
    state = next((name for name in ("idle", "attack", "active") if name in parts), None)
    if state is None:
        raise ValueError("Cannot determine scenario state from {}".format(path.name))

    if "both" in parts:
        modality = "both"
    else:
        modality_parts = [name for name in ("audio", "video") if name in parts]
        if not modality_parts:
            raise ValueError("Cannot determine modality from {}".format(path.name))
        modality = modality_parts[0]
    return modality, state


def average_runs(runs, scope, modality, state):
    keys = (
        "first_1024_seconds",
        "first_1024_seconds_per_bit",
        "all_bits_seconds",
        "all_bits_seconds_per_bit",
    )
    row = {
        "scope": scope,
        "modality": modality,
        "state": state,
        "files": len(runs),
        "rng_values": sum(run["rng_values"] for run in runs),
        "total_bits": sum(run["total_bits"] for run in runs),
    }

    for key in keys:
        values = [run[key] for run in runs if run[key] is not None]
        row["avg_" + key] = mean(values) if values else None

    cpu_count = sum(run["cpu_count"] for run in runs)
    memory_count = sum(run["memory_count"] for run in runs)
    row["avg_cpu_percent_of_one_core"] = (
        sum(run["cpu_total"] for run in runs) / cpu_count if cpu_count else None
    )
    row["avg_memory_rss_bytes"] = (
        sum(run["memory_total"] for run in runs) / memory_count
        if memory_count
        else None
    )
    return row


def main():
    files = sorted(INPUT_DIR.rglob("*.csv"))
    if not files:
        raise FileNotFoundError("No CSV files found under {}".format(INPUT_DIR))

    grouped_runs = {}
    all_runs = []
    for path in files:
        modality, state = scenario_from_path(path)
        run = read_run(path)
        grouped_runs.setdefault((modality, state), []).append(run)
        all_runs.append(run)

    rows = [average_runs(all_runs, "overall", "all", "all")]
    for modality in ("audio", "video", "both"):
        for state in ("idle", "attack", "active"):
            runs = grouped_runs.get((modality, state), [])
            if runs:
                rows.append(average_runs(runs, "scenario", modality, state))

    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    with OUTPUT_FILE.open("w", encoding="utf-8", newline="") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=SUMMARY_FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    print("Wrote {} summary rows to {}".format(len(rows), OUTPUT_FILE))


if __name__ == "__main__":
    main()
