import os
#!/usr/bin/env python3
"""Pure-Python EF2 -> EF1 audio upgrade packer.

Maps Elite Force II's 44.1 kHz 16-bit PCM weapon and footstep WAVs onto
EF1's exact matching sound paths and packs them into BaseEF/zz_ef2_audio.pk3.
CPU-only, read-only access to the EF2 GOG install.
"""
from __future__ import annotations

import io
import pathlib
import sys
import wave
import zipfile

EF2_BASE = pathlib.Path(r"G:\games\Star Trek Elite Force II\base")
EF1_BASE = pathlib.Path(os.environ.get("EF1_BASE", str(pathlib.Path(__file__).resolve().parent.parent / "BaseEF")))
OUT_PK3 = EF1_BASE / "zz_ef2_audio.pk3"

WEAPON_MAP = [
    # Compression Rifle
    ("sound/weapons/comprifle/compfire1.wav",     ["sound/weapons/prifle/fire.wav"]),
    ("sound/weapons/comprifle/compaltfire1.wav",  ["sound/weapons/prifle/alt_fire.wav", "sound/weapons/prifle/alt_fire_new.wav"]),
    # Phaser
    ("sound/weapons/phaser/phaser_kill.wav",      ["sound/weapons/phaser/phaserfiring.wav"]),
    ("sound/weapons/phaser/phaser_alt.wav",       ["sound/weapons/phaser/altphaserfiring.wav"]),
    ("sound/weapons/phaser/phaser_kill_stop.wav", ["sound/weapons/phaser/phaserstop.wav", "sound/weapons/phaser/altphaserstop.wav"]),
    # I-MOD
    ("sound/weapons/imod/imodfire.wav",           ["sound/weapons/imod/fire.wav"]),
    ("sound/weapons/imod/imod_altfire.wav",       ["sound/weapons/imod/alt_fire.wav"]),
    # Grenade Launcher
    ("sound/weapons/grenade/grenfire1.wav",       ["sound/weapons/glauncher/fire.wav"]),
    ("sound/weapons/grenade/grenfire2.wav",       ["sound/weapons/glauncher/alt_fire.wav"]),
    ("sound/weapons/grenade/gren_bounce.wav",     ["sound/weapons/glauncher/bounce1.wav", "sound/weapons/glauncher/bounce2.wav"]),
    # Tetryon Pulse Disruptor
    ("sound/weapons/tetryon/tetryon_fire.wav",    ["sound/weapons/tetrion/fire.wav"]),
    ("sound/weapons/tetryon/tetryon_altfire.wav", ["sound/weapons/tetrion/alt_fire.wav"]),
    ("sound/weapons/tetryon/tetryon_bounce.wav",  ["sound/weapons/tetrion/ricochet1.wav", "sound/weapons/tetrion/ricochet2.wav", "sound/weapons/tetrion/ricochet3.wav"]),
    # Quantum / Photon Burst
    ("sound/weapons/photon/photon_fire01.wav",    ["sound/weapons/quantum/fire.wav"]),
    ("sound/weapons/photon/photon_altfire01.wav", ["sound/weapons/quantum/alt_fire.wav"]),
]

FOOTSTEP_MAP = [
    ("sound/footsteps/default/", "sound/player/footsteps/boot"),
    ("sound/footsteps/metal/",   "sound/player/footsteps/clank"),
    ("sound/footsteps/splash/",  "sound/player/footsteps/splash"),
    ("sound/footsteps/squishy/", "sound/player/footsteps/flesh"),
]


class PakIndex:
    def __init__(self, base_dir: pathlib.Path) -> None:
        self.paks = sorted(base_dir.glob("pak*.pk3"), key=lambda p: p.name.lower())
        self.entries: dict[str, tuple[pathlib.Path, str]] = {}
        for pak in self.paks:
            with zipfile.ZipFile(pak, "r") as zf:
                for n in zf.namelist():
                    if not n.endswith("/"):
                        self.entries[n.lower().replace("\\", "/")] = (pak, n)

    def read(self, path: str) -> bytes | None:
        hit = self.entries.get(path.lower().replace("\\", "/"))
        if not hit:
            return None
        pak, orig = hit
        with zipfile.ZipFile(pak, "r") as zf:
            return zf.read(orig)


def validate_pcm_wav(data: bytes) -> tuple[int, int, int] | None:
    try:
        with wave.open(io.BytesIO(data), "rb") as w:
            if w.getcomptype() != "NONE":
                return None
            return (w.getnchannels(), w.getsampwidth(), w.getframerate())
    except Exception:
        return None


def main() -> int:
    ef2 = PakIndex(EF2_BASE)
    ef1 = PakIndex(EF1_BASE)

    out_files: dict[str, bytes] = {}
    skipped: list[str] = []

    for src, targets in WEAPON_MAP:
        data = ef2.read(src)
        if not data:
            skipped.append(f"MISSING EF2: {src}")
            continue
        fmt = validate_pcm_wav(data)
        if not fmt:
            skipped.append(f"INVALID WAV: {src}")
            continue
        for dst in targets:
            if dst.lower() in ef1.entries:
                out_files[dst] = data
                print(f"  OK {dst:42s} <- {src} ({fmt[2]}Hz, {fmt[1]*8}bit, {fmt[0]}ch)")
            else:
                skipped.append(f"MISSING EF1 target: {dst}")

    for src_dir, dst_prefix in FOOTSTEP_MAP:
        src_wavs = sorted(k for k in ef2.entries if k.startswith(src_dir) and k.endswith(".wav") and "land" not in k)
        for idx in range(1, 5):
            dst = f"{dst_prefix}{idx}.wav"
            if dst.lower() not in ef1.entries:
                continue
            if idx - 1 >= len(src_wavs):
                continue
            src = src_wavs[idx - 1]
            data = ef2.read(src)
            if not data:
                continue
            fmt = validate_pcm_wav(data)
            if not fmt:
                skipped.append(f"INVALID WAV: {src}")
                continue
            out_files[dst] = data
            print(f"  OK {dst:42s} <- {src} ({fmt[2]}Hz, {fmt[1]*8}bit, {fmt[0]}ch)")

    tmp = OUT_PK3.with_suffix(".pk3.tmp")
    with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1) as zf:
        for arc, data in sorted(out_files.items()):
            zf.writestr(arc, data)
    tmp.replace(OUT_PK3)

    size_mb = OUT_PK3.stat().st_size / (1024 * 1024)
    print(f"\nWrote {OUT_PK3} ({size_mb:.2f} MB, {len(out_files)} WAV files)")
    if skipped:
        print(f"Skipped ({len(skipped)}):")
        for s in skipped:
            print(f"  - {s}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
