import re
from pathlib import Path

# This file aims to extract interesting data from the output file given, and returns it
# We look at:
# * Frquency
# * Block Frequency
# * Cumulative Sums (1)
# * Cumulative Sums (2)
# * Runs
# * Longest Run
# * Rank
# * FFT

patterns = [r'\d+/\d+\s+Frequency\n',
            r'\d+/\d+\s+BlockFrequency\n',
            r'\d+/\d+\s+CumulativeSums\n',
            r'\d+/\d+\s+LongestRun\n',
            r'\d+/\d+\s+Runs\n',
            r'\d+/\d+\s+Rank\n',
            r'\d+/\d+\s+FFT\n'
            ]

regexes = {p: re.compile(p) for p in patterns}
results = []

path = (
    Path(__file__).resolve().parent
    / 'NIST-Statistical-Test-Suite'
    / 'sts'
    / 'experiments'
    / 'AlgorithmTesting'
    / 'finalAnalysisReport.txt'
)

def extract_resutls():
    for i, line in enumerate(open(path)):
        for pat, regex in regexes.items():
            # first find the right line
            result = regex.findall(line)
            if result:
                # convert to simple numbers
                for result_i in result:
                    numbers = re.findall(r'\d+', result_i)
                    # only pick out the numerator (denominator = bitstreams (default: 100))
                    results.append(numbers[0]) 

    if len(results) != 8:
        print("Not all values were detected! Exiting...")
        exit(1)

    return results
