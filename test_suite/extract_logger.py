import csv
import pandas as pd
import sys
from pathlib import Path


if len(sys.argv[1:]) < 1:
    print("No file given! \nUse as python3 ./extract_logger.py <file_name>.\nExiting...")
    sys.exit(0)
else:
    file_name = sys.argv[1]
#file_name = "rng_output_20261128_024435_018263"

logs_directory = Path(__file__).resolve().parent.parent / "PeripheRNG" / "logs"
df = pd.read_csv(logs_directory / f"{file_name}.csv")
print(df[["timestamp","bit_width","audio_used"]])
