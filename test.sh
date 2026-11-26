#!/bin/bash
#
# Module: test.sh
# automatically compiles and runs a test on "nistfile.bin" with 100 bit streams

FILESIZE=$(stat -c%s "nistfile.bin")
BITSTREAMS=100
ASSES_SIZE=$(($FILESIZE / $BITSTREAMS))

cd NIST-Statistical-Test-Suite

./setup.sh

cd sts

make 

#./assess $ASSES_SIZE <../test/data-pi-all-10-streams.txt


#cat experiments/AlgorithmTesting/finalAnalysisReport.txt

cd ../..

python3 ./extract_results.py
#freq, blfreq, cmsm1, cmsm2, longrun, runs, rank, fft = 


