#!/bin/bash

#set -e
BITSTREAMS=100

# Arguments
BIN_DIR='../result_binaries/trng-group-alette'
SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
NIST_DIR="$SCRIPT_DIR/NIST-Statistical-Test-Suite"

# Copy final report
mkdir -p "$SCRIPT_DIR/finalAnalysisReports"


cd $BIN_DIR

for file in *; do

    if [ -f "$file" ]; then
        # Calculate stream length in bits
        FILESIZE=$(stat -c%s "$PWD/$file")
        ASSES_SIZE=$((FILESIZE * 8 / BITSTREAMS))

        cd "$NIST_DIR/sts"

        echo BINARY FILE: $file

        BIN_FILE_TXT="${file%.*}"

# Construct NIST input file
cat > "$NIST_DIR/test/data-pi-all-10-streams.txt" <<EOF
0
../../../result_binaries/trng-group-alette/$file
1
0
$BITSTREAMS
1
EOF

        # Run NIST statistical tests
        ./assess "$ASSES_SIZE" < "$NIST_DIR/test/data-pi-all-10-streams.txt"

        cp experiments/AlgorithmTesting/finalAnalysisReport.txt \
        "$SCRIPT_DIR/finalAnalysisReports/$BIN_FILE_TXT.txt"

        echo "Report saved: $SCRIPT_DIR/finalAnalysisReports/$BIN_FILE_TXT.txt"

    fi
done
