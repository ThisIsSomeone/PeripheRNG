# A file with helper functions to write NIST compatible files
# by Alette Farzad, Sam Hoijtema and Lianne van den Bosch

import time
from pathlib import Path

# Prompts how many values to write into the NIST file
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

# Prompts the NIST file name (.bin)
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

# Writes the values away to the NIST file
# Does this as unsigned to prevent OverflowError on Windows when writing negative values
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

# Appends a number to the filename before the extension for automated testing
def numbered_filename(filename, file_index):
    filename_parts = filename.split('.')
    if len(filename_parts) > 1:
        return '.'.join(filename_parts[:-1]) + "_" + str(file_index) + "." + filename_parts[-1]
    return filename
