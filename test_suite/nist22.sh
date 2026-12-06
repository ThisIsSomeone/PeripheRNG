#!/bin/bash
#
# Module: test.sh
# automatically compiles and runs a test on "nistfile.bin" with 100 bit streams

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
APP_DIR="$SCRIPT_DIR/../PeripheRNG"
NIST_DIR="$SCRIPT_DIR/NIST-Statistical-Test-Suite"

FILESIZE=$(stat -c%s "$APP_DIR/nistfile.bin")
BITSTREAMS=100
ASSES_SIZE=$(($FILESIZE / $BITSTREAMS))

cd "$NIST_DIR"

./setup.sh

cd sts

make 

#./assess $ASSES_SIZE <../test/data-pi-all-10-streams.txt


#cat experiments/AlgorithmTesting/finalAnalysisReport.txt

cd "$SCRIPT_DIR"

python3 ./extract_NIST_results.py
#freq, blfreq, cmsm1, cmsm2, longrun, runs, rank, fft = 


