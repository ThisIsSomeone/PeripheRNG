#def __init__(self,
                    audio_format = pyaudio.paInt32,
                    audio_samplerate = 48000,
                    buffer_size = 1024,
                    camera_index = 1
        ):

rng = EvRNG(buffer_size=1024,
            audio_format=pyaudio.paInt16,
            audio_samplerate=48000,
            camera_index = 1)               # make rng instance
rng.start()                                 # start rng in a background thread

# get a random int every 0.1 seconds
for i in range(10):
    print(rng.getint64())
    time.sleep(1)

rng.stop()                                  # stop the rng background thread
rng.free()                                  # de-init the rng