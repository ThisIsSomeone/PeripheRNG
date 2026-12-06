import re

import matplotlib.pyplot as plt
import os
import subprocess
import sys
import numpy as np

#%%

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

p_val= r'0.\d+\s+[*]?\s+'
p_val_wrong= r'----\s+[*]?\s+'


# patterns = [p_val+r'\d+/100\s+[*]?\s+Frequency\n',
#             p_val+r'\d+/100\s+[*]?\s+BlockFrequency\n',
#             p_val+r'\d+/100\s+[*]?\s+CumulativeSums\n',
#             p_val+r'\d+/100\s+[*]?\s+LongestRun\n',
#             p_val+r'\d+/100\s+[*]?\s+Runs\n',
#             p_val+r'\d+/100\s+[*]?\s+Rank\n',
#             p_val+r'\d+/100\s+[*]?\s+FFT\n',
#             p_val+r'\d+/100\s+[*]?\s+'
#             ]

patterns = [p_val+r'\d+/\d+\s+[*]?\s+|'+p_val_wrong+r'\d+/\d+\s+[*]?\s+'
            ]



regexes = {p: re.compile(p) for p in patterns}

path = r"C:/Users/liann/Documents/CS_MSc/y2/SSS/assignment2/PeripheRNG/NIST-Statistical-Test-Suite/sts/experiments/AlgorithmTesting/finalAnalysisReport.txt"
# (
#     Path(__file__).resolve().parent
#     / 'NIST-Statistical-Test-Suite'
#     / 'sts'
#     / 'experiments'
#     / 'AlgorithmTesting'
#     / 'finalAnalysisReport.txt'
# )

def extract_one_test(path):

    with open(path) as file :
        p_vals = []
        fractions = []

        for i, line in enumerate(file):
            for pat, regex in regexes.items():
                # first find the right line
                result = regex.findall(line)
                if result:
                    # convert to simple numbers
                    for result_i in result:
                        new = result_i.replace("----", "0.0")

                        numbers = re.findall(r'\d+', new)
                        p_vals.append(float(numbers[0]+"."+numbers[1]))
                        fractions.append(float(numbers[2])/float(numbers[3]))
                        #print(numbers)

        if len(p_vals) < 8:
            print(len(p_vals))
            print("Not all values were detected! Exiting...")
            sys.exit(1)

    return p_vals, fractions


#%%

final_analysis_dir = r'C:/Users/liann/Documents/CS_MSc/y2/SSS/assignment2/PeripheRNG/Test_Suite/finalAnalysisReports/'  # set directory path

# analyze all files
p_vals_tot = []
fractions_tot = []

p_vals_10 = []
fractions_10 = []
j = 0
k = 0

for entry in os.scandir(final_analysis_dir):
    if entry.is_file():  # check if it's a file
        j+=1

        p_vals, fractions = extract_one_test(final_analysis_dir+entry.name)
        p_vals_tot.append(p_vals)
        fractions_tot.append(fractions)

        p_vals_10.append(p_vals)
        fractions_10.append(fractions)




        if j == 10:
            k += 1

            if j == 30:
                j = 0

            if k == 9:


                print(entry.name)

                print("p-val:", round(np.mean(p_vals_10),5), "± ", round(np.std(p_vals_10),5))

                print("frac: ", round(np.mean(fractions_10),5), "± ", round(np.std(fractions_10),5) ,"\n")

                p_vals_10_0 = []
                fractions_10_0 = []










#%%


results = np.array(fractions_tot)
Freq, BlockFreq, CumSums1, CumSums2, LongestRun, Runs, Rank, FFT = results.transpose()

p_results = np.array(p_vals_tot)
p_Freq, p_BlockFreq, p_CumSums1, p_CumSum2, p_LongestRun, p_Runs, p_Rank, p_FFT = p_results.transpose()



#%%
import matplotlib

val_max= 9
val_min= -2

cmap = matplotlib.cm.magma.reversed()
norm = matplotlib.colors.Normalize(vmin=val_min, vmax=val_max)

axis_names = ["Freqency", "Block Frequency", "Cumulative Sums 1", "Cumulative Sums 2", "Longest Run", "Runs", "Rank", "FFT"]

fig, ax = plt.subplots(8, 1, sharex=True)
fig.set_figheight(10)

results = np.array(fractions_tot)


data_10 = []
ax[4].set_ylabel('Number of instances')
ax[-1].set_xlabel('p-value')

for i, data in enumerate(results.transpose()):
    mean = np.mean(data)
    std = np.std(data)

    data_10.append(data)

    y, bins, _ = ax[i].hist(data, bins=6, range=[0.95, 1.0], color = cmap(norm(i)))#, alpha = 0.5)
    height = np.max(y)/3

    ax[i].text(0.952, np.max(y)-height, axis_names[i], ha='left', va='center', size=15, color=cmap(norm(8)), font='Times New Roman')
    ax[i].spines['top'].set_visible(False)
    ax[i].spines['right'].set_visible(False)


    bincenters = (bins[1:]+bins[:-1])/2

    ax[i].plot([mean-std/2, mean+std/2], [height,height], color=cmap(norm(i)))
    ax[i].plot([mean-std/2, mean+std/2], [height,height], color='white', alpha = 0.5)
    ax[i].scatter(mean, height, color = 'white', alpha=0.8)

    ax[i].set_xlim(0.95,1)
    #ax[i].plot(bincenters, y, color = cmap(norm(i)))


# plt.bar(["freq", "blockfreq", "cumsum1", "cumsum2", "longest run", "runs", "rank", "fft"], results)
# plt.show()
#plt.bar(p_vals_tot)



