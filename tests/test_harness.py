import audioop
import math

from fincount.harness.audio import SAMPLE_RATE, fit_noise, mix_at_snr, noise_gain_for_snr, rms
from fincount.harness.scoring import ExpectedEntry, compare_fields, percentile


def tone(frequency: float, length_seconds: float, amplitude: int) -> bytes:
    count = int(SAMPLE_RATE * length_seconds)
    samples = (int(amplitude * math.sin(2 * math.pi * frequency * i / SAMPLE_RATE)) for i in range(count))
    return b"".join(s.to_bytes(2, "little", signed=True) for s in samples)


def test_noise_gain_puts_speech_the_requested_db_above_noise():
    speech, noise = tone(440, 0.5, 8000), tone(97, 0.2, 3000)
    mixed_noise = audioop.mul(fit_noise(noise, len(speech)), 2, noise_gain_for_snr(rms(speech), rms(noise), 10))
    measured = 20 * math.log10(rms(speech) / rms(mixed_noise))
    assert abs(measured - 10) < 0.2


def test_fit_noise_loops_and_crops_to_length():
    assert len(fit_noise(b"\x01\x00" * 10, 100)) == 100
    assert len(fit_noise(b"\x01\x00" * 1000, 24)) == 24
    assert fit_noise(b"", 8) == b"\x00" * 8


def test_mix_keeps_length_and_adds_energy():
    speech, noise = tone(440, 0.3, 6000), tone(97, 0.1, 6000)
    mixed = mix_at_snr(speech, noise, 0)
    assert len(mixed) == len(speech)
    assert rms(mixed) > rms(speech)


def test_compare_fields_is_lenient_on_names_and_strict_on_numbers():
    expected = ExpectedEntry(file="a.wav", buyer_name="Selvi", fish_name="sankara",
                             kilograms=10, rate_per_kilogram=380, payment_mode="credit")
    got = {"buyer_name": "Selvi akka", "fish_name": "Sankara", "kilograms": 10.0,
           "rate_per_kilogram": 350, "payment_mode": "kadan"}
    result = compare_fields(expected, got)
    assert result == {"buyer_name": True, "fish_name": True, "kilograms": True,
                      "rate_per_kilogram": False, "payment_mode": True}
    assert all(not ok for ok in compare_fields(expected, None).values())


def test_percentile():
    assert percentile([5, 1, 3], 0.5) == 3
    assert percentile([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 0.95) == 10
    assert percentile([], 0.5) is None
