"""WAV helpers for the latency harness, standard library only (Python 3.12).

Everything is 16 kHz, mono, 16-bit PCM once loaded, which is what the Live API
and the trader page send. Phone recordings must be converted to WAV first:
    ffmpeg -i clip.m4a -ac 1 -ar 16000 -sample_fmt s16 clip.wav
"""

import math
import warnings
import wave
from pathlib import Path

with warnings.catch_warnings():
    warnings.simplefilter("ignore", DeprecationWarning)  # audioop goes away in 3.13; we pin 3.12
    import audioop

SAMPLE_RATE = 16000
SAMPLE_WIDTH = 2


def load_pcm(path: Path) -> bytes:
    """Read any PCM WAV and return 16 kHz mono 16-bit samples."""
    with wave.open(str(path), "rb") as wav:
        frames = wav.readframes(wav.getnframes())
        width, channels, rate = wav.getsampwidth(), wav.getnchannels(), wav.getframerate()
    if width != SAMPLE_WIDTH:
        frames = audioop.lin2lin(frames, width, SAMPLE_WIDTH)
    if channels == 2:
        frames = audioop.tomono(frames, SAMPLE_WIDTH, 0.5, 0.5)
    if rate != SAMPLE_RATE:
        frames, _ = audioop.ratecv(frames, SAMPLE_WIDTH, 1, rate, SAMPLE_RATE, None)
    return frames


def save_pcm(path: Path, pcm: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(SAMPLE_WIDTH)
        wav.setframerate(SAMPLE_RATE)
        wav.writeframes(pcm)


def rms(pcm: bytes) -> float:
    return float(audioop.rms(pcm, SAMPLE_WIDTH)) if pcm else 0.0


def seconds(pcm: bytes) -> float:
    return len(pcm) / (SAMPLE_RATE * SAMPLE_WIDTH)


def noise_gain_for_snr(speech_rms: float, noise_rms: float, snr_db: float) -> float:
    """Factor to multiply the noise by so that speech is `snr_db` above it."""
    if noise_rms == 0:
        return 0.0
    return speech_rms / (noise_rms * 10 ** (snr_db / 20))


def fit_noise(noise: bytes, length: int, offset: int = 0) -> bytes:
    """Loop or crop the noise to exactly `length` bytes, starting at `offset`."""
    if not noise:
        return b"\x00" * length
    offset = (offset // SAMPLE_WIDTH) * SAMPLE_WIDTH % len(noise)
    rotated = noise[offset:] + noise[:offset]
    repeats = math.ceil(length / len(rotated))
    return (rotated * repeats)[:length]


def mix_at_snr(speech: bytes, noise: bytes, snr_db: float, offset: int = 0) -> bytes:
    gain = noise_gain_for_snr(rms(speech), rms(noise), snr_db)
    bed = audioop.mul(fit_noise(noise, len(speech), offset), SAMPLE_WIDTH, gain)
    return audioop.add(speech, bed, SAMPLE_WIDTH)
