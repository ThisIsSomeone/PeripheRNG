EXEC_PATH="SP800-90B_EntropyAssessment/cpp/"
RESULT_PATH=$(realpath result_binaries)/
cd "${EXEC_PATH}"


results_file="${RESULT_PATH}nist90b-results.csv"
echo $results_file
touch ${results_file}
echo "file, min-entropy per bit, Chi-squared independence score, independence p-value, Chi-squared goodness of fit, fit p-value" > ${results_file}

for file in $RESULT_PATH*; do
    filename=$(basename ${file})
    echo "Testing ${filename}:"

    results="$(./ea_iid -c -v -a $file)"
    minentropy=$(echo "${results}" | grep -A 3 "" | grep "h':" | awk '{print $NF}')
    chiindependence=$(echo "${results}" | grep -A 3 "independence" | grep "score" | awk '{print $NF}')
    chigoodnessfit=$(echo "${results}" | grep -A 3 "goodness of fit" | grep "score" | awk '{print $NF}')
    pvalue1=$(echo "${results}" | grep -A 3 "independence" | grep "p-value" | awk '{print $NF}')
    pvalue2=$(echo "${results}" | grep -A 3 "goodness of fit" | grep "p-value" | awk '{print $NF}')

    echo "${filename}, ${minentropy}, ${chiindependence}, ${pvalue1}, ${chigoodnessfit}, ${pvalue2}" >> ${results_file}
done

echo ""
echo "Done!!!!!!!!!"
