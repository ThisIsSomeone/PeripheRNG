PeripheRNG
A random number generator using video and audio input as a source of entropy.
Made by Lianne van den Bosch (s3341984), Alette Farzad (s2506562), and Sam van Hoijtema (s3255522) for the System and Software Security course at Leiden University.

*Running*
Install dependencies from requirements.txt, and run the main.py script found in the PeripheRNG directory.

*Files*
├── assets                          : Block diagram of the code structure
├── PeripheRNG                      : Directory containing the main scripts
│   ├── audio.py                    : Functions related to PyAudio and camera (de)initialization
│   ├── camera.py                   : The CameraInterface class, and other functions related to OpenCV
│   ├── device_config.py            : Helpers for selecting the correct input devices
│   ├── evrng.py                    : The core EvRNG class
│   ├── logging.py                  : Functions related to the verbose logging option
│   ├── main.py                     : Command line interface for EvRNG
│   └── nist_output.py              : Functions to write resutls to binary files
└── test_suite                      : Directory of scripts to automate testing with NIST SP 800-22 and -90b