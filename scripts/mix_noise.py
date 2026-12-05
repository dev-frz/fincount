"""Lay market noise under clean entry recordings at fixed signal-to-noise ratios.

    python scripts/mix_noise.py --noise recordings/noise/market.wav --snr 20 10 0

Reads every WAV in recordings/clean, writes recordings/mixed/<snr>db/<name>.wav
plus recordings/mixed/clean/<name>.wav, and copies entries.json alongside so
run_latency.py can score each condition. Each clip gets a different slice of the
noise so the bed is not identical every time.
"""

import argparse
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fincount.harness.audio import load_pcm, mix_at_snr, save_pcm, seconds  # noqa: E402

ROOT = Path(__file__).resolve().parents[1] / "recordings"


def main(noise_path: Path, snrs: list[float]) -> None:
    clean_dir, out_dir = ROOT / "clean", ROOT / "mixed"
    clips = sorted(clean_dir.glob("*.wav"))
    if not clips:
        sys.exit(f"no WAV files in {clean_dir}. Convert with: ffmpeg -i clip.m4a -ac 1 -ar 16000 -sample_fmt s16 {clean_dir}/clip.wav")
    noise = load_pcm(noise_path)
    print(f"noise: {seconds(noise):.1f} s from {noise_path.name}; {len(clips)} clean clips")
    for index, clip in enumerate(clips):
        speech = load_pcm(clip)
        save_pcm(out_dir / "clean" / clip.name, speech)
        for snr in snrs:
            offset = (index * 7919 * 2) % max(len(noise), 1)
            save_pcm(out_dir / f"{int(snr)}db" / clip.name, mix_at_snr(speech, noise, snr, offset))
    manifest = clean_dir / "entries.json"
    if manifest.exists():
        for condition in ["clean", *[f"{int(s)}db" for s in snrs]]:
            shutil.copy(manifest, out_dir / condition / "entries.json")
    else:
        print(f"warning: {manifest} not found; run_latency.py will measure latency but cannot score fields")
    print(f"wrote {out_dir}/{{clean,{','.join(f'{int(s)}db' for s in snrs)}}}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--noise", type=Path, required=True, help="market noise WAV, any rate")
    parser.add_argument("--snr", type=float, nargs="+", default=[20, 10, 0], help="signal-to-noise ratios in dB")
    args = parser.parse_args()
    main(args.noise, args.snr)
