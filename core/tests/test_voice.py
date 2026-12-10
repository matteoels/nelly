import numpy as np

from nelly.voice.audio import FRAME_BYTES, SAMPLE_RATE, Segmenter, level_dbfs, speech_level_dbfs


def tone(seconds, amp=0.3, freq=220):
    t = np.arange(int(SAMPLE_RATE * seconds)) / SAMPLE_RATE
    return (np.sin(2 * np.pi * freq * t) * amp * 32767).astype(np.int16).tobytes()


def silence(seconds):
    return np.zeros(int(SAMPLE_RATE * seconds), dtype=np.int16).tobytes()


def test_levels():
    assert level_dbfs(silence(0.5)) < -80
    loud = level_dbfs(tone(0.5, 0.5))
    quiet = level_dbfs(tone(0.5, 0.01))
    assert loud > -10 and quiet < -40
    assert speech_level_dbfs(silence(1) + tone(0.5, 0.5)) > -10


def test_segmenter_energy_fallback():
    seg = Segmenter()
    seg._vad = None  # détection par énergie, déterministe pour le test
    stream = silence(1) + tone(1.2, 0.3) + silence(1.5) + tone(0.6, 0.3) + silence(1.0)
    segments = []
    for i in range(0, len(stream), FRAME_BYTES * 2):
        segments += seg.feed(stream[i:i + FRAME_BYTES * 2])
    assert len(segments) == 2
    first = len(segments[0]) / 2 / SAMPLE_RATE
    assert 1.2 < first < 2.5
