import sys, time, threading
sys.path.insert(0, "/workspace/abbas-voice")
import numpy as np
from tests.test_pipeline_e2e import load_wav
from abbas.assistant import Assistant
from abbas.config import Config

audio = load_wav("/downloads/mic-test-a687d766-eb023ffd.wav")
config = Config({"stt": {"model": "small", "wake_model": "small"},
                 "behavior": {"silence_ms": 600, "min_speech_ms": 250},
                 "ui": {"beep_on_speech_start": False, "ack_phrase": ""}})
a = Assistant(config, log=None, dry_run=True)
print("wake is command:", a.wake_stt is a.command_stt, a.wake_stt.model_size)
mic = a.mic
mic.open = lambda: None
frame = mic.vad.config.frame_samples
frames = [audio[i:i+frame] for i in range(0, len(audio)-frame+1, frame)]
print("frames", len(frames), "audio", round(len(audio)/16000,2), "s")

handled = []
orig = a.handle
a.handle = lambda t: (handled.append(t), orig(t))

done = threading.Event()
def producer():
    for f in frames:
        mic._queue.put(f)
        time.sleep(0.030)
    done.set()
threading.Thread(target=producer, daemon=True).start()

rounds = 0
t0 = time.time()
while time.time() - t0 < 90:
    before = mic._queue.qsize()
    a._one_round()
    rounds += 1
    print(f"round {rounds}: queue before {before} after {mic._queue.qsize()} speaking={a.speaking}")
    if done.is_set() and mic._queue.empty():
        break
print("handled:", handled)
