import time
from pathlib import Path


def prompt_count(default_count, label):
    while True:
        try:
            in_count = input(
                f"{label} (default {default_count}): "
            ).strip()

            if in_count:
                count = int(in_count)
            else:
                count = default_count

            if count <= 0:
                raise ValueError

            return count
        except ValueError:
            print("Enter a positive integer.")


def prompt_filename(default_filename):
    while True:
        inputstr = input(
            f"File to write to (default {default_filename}): "
        ).strip()

        if not inputstr:
            return default_filename

        if Path(inputstr).name in ("", ".", ".."):
            print("Invalid file name.")
            continue

        return inputstr


def write_values(rng, outfile, count, log_value=None, poll_health=None):
    i = 0
    while i < count:
        n = rng.getint64(verbose=False)

        if n is None:
            if not rng.running:
                raise RuntimeError("Capture stopped before all requested values were generated")
            time.sleep(0.005)
            continue

        unsigned_n = int(n) & ((1 << 64) - 1)
        outfile.write(unsigned_n.to_bytes(8, byteorder="big", signed=False))

        if log_value is not None:
            log_value(unsigned_n)
        if poll_health is not None:
            poll_health()

        i += 1


def numbered_filename(filename, file_index):
    filename_parts = filename.split('.')
    if len(filename_parts) > 1:
        return '.'.join(filename_parts[:-1]) + "_" + str(file_index) + "." + filename_parts[-1]
    return filename
