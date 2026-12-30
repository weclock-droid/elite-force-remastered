import os
#!/usr/bin/env python3
"""CPU-only extraction, classification, upscaling, and .pk3 packing pipeline
for a custom Star Trek: Voyager - Elite Force + Expansion Pack HD texture pack.

Subcommands:
  extract   Extract textures from BaseEF/pak0..3.pk3 into hd_pack/raw/ and write manifest.json
  upscale   Batch-upscale extracted textures into hd_pack/upscaled/ (supports resume)
  pack      Pack hd_pack/upscaled/ into BaseEF/zzz_custom_hd.pk3
"""
from __future__ import annotations

import argparse
import collections
import json
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

from PIL import Image

ROOT = Path(os.environ.get("EF1_ROOT", str(Path(__file__).resolve().parent.parent)))
BASE_EF = ROOT / "BaseEF"
HD_ROOT = ROOT / "hd_pack"
RAW_DIR = HD_ROOT / "raw"
UPSCALED_DIR = HD_ROOT / "upscaled"
MANIFEST_PATH = HD_ROOT / "manifest.json"
DEFAULT_OUT_PK3 = BASE_EF / "zzz_custom_hd.pk3"

IMAGE_EXTS = {".jpg", ".jpeg", ".tga", ".png", ".bmp"}
WORLD_DIRS = {"textures", "env", "levelshots"}
UI_DIRS = {"menu", "gfx", "icons", "sprites"}


def classify_bucket(rel_path: str, width: int, height: int, readable: bool) -> str:
    if not readable or max(width, height) <= 16:
        return "skip"
    top = rel_path.split("/", 1)[0].lower()
    if top in WORLD_DIRS:
        return "world"
    if top == "models":
        return "models"
    if top in UI_DIRS:
        return "ui"
    return "world"


def detect_alpha(img: Image.Image) -> bool:
    if img.mode in ("RGBA", "LA"):
        alpha = img.getchannel("A")
        mn, _ = alpha.getextrema()
        return mn < 255
    if img.mode == "P" and "transparency" in img.info:
        rgba = img.convert("RGBA")
        mn, _ = rgba.getchannel("A").getextrema()
        return mn < 255
    return False


def cmd_extract(args: argparse.Namespace) -> int:
    base_ef = Path(args.base_ef)
    raw_dir = Path(args.raw_dir)
    manifest_path = Path(args.manifest)

    paks = sorted(base_ef.glob("pak*.pk3"))
    if not paks:
        sys.exit(f"ERROR: No pak*.pk3 files found in {base_ef}")

    raw_dir.mkdir(parents=True, exist_ok=True)

    # Track winning entry per lowercase relative path (later pak overrides earlier pak)
    entries: dict[str, tuple[Path, str]] = {}
    for pak in paks:
        with zipfile.ZipFile(pak, "r") as zf:
            for name in zf.namelist():
                if name.endswith("/"):
                    continue
                ext = Path(name).suffix.lower()
                if ext in IMAGE_EXTS:
                    entries[name.lower()] = (pak, name)

    print(f"Found {len(entries)} unique image entries across {[p.name for p in paks]}")

    # Extract grouped by pak to avoid reopening zip archives repeatedly
    by_pak: dict[Path, list[str]] = collections.defaultdict(list)
    for _, (pak, orig_name) in sorted(entries.items()):
        by_pak[pak].append(orig_name)

    extracted_meta: list[dict] = []
    bucket_counts: collections.Counter[str] = collections.Counter()
    alpha_counts: collections.Counter[str] = collections.Counter()
    res_hist: collections.Counter[str] = collections.Counter()
    unreadable: list[str] = []
    total_bytes = 0
    t0 = time.time()

    for pak in paks:
        names = by_pak.get(pak, [])
        if not names:
            continue
        with zipfile.ZipFile(pak, "r") as zf:
            for name in names:
                rel = name.replace("\\", "/")
                out_path = raw_dir / Path(rel)
                out_path.parent.mkdir(parents=True, exist_ok=True)
                data = zf.read(name)
                out_path.write_bytes(data)
                total_bytes += len(data)

                ext = out_path.suffix.lower()
                width = height = 0
                mode = ""
                has_alpha = False
                readable = False
                try:
                    with Image.open(out_path) as im:
                        im.load()
                        width, height = im.size
                        mode = im.mode
                        has_alpha = detect_alpha(im)
                        readable = True
                except Exception as exc:
                    unreadable.append(f"{rel} ({exc})")

                bucket = classify_bucket(rel, width, height, readable)
                bucket_counts[bucket] += 1
                if has_alpha:
                    alpha_counts[bucket] += 1

                if readable:
                    m = max(width, height)
                    if m <= 16:
                        res_hist["<=16"] += 1
                    elif m <= 64:
                        res_hist["17-64"] += 1
                    elif m <= 128:
                        res_hist["65-128"] += 1
                    elif m <= 256:
                        res_hist["129-256"] += 1
                    elif m <= 512:
                        res_hist["257-512"] += 1
                    elif m <= 1024:
                        res_hist["513-1024"] += 1
                    else:
                        res_hist[">1024"] += 1

                extracted_meta.append(
                    {
                        "path": rel,
                        "source_pak": pak.name,
                        "ext": ext,
                        "width": width,
                        "height": height,
                        "mode": mode,
                        "has_alpha": has_alpha,
                        "bucket": bucket,
                    }
                )

    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(extracted_meta, indent=2), encoding="utf-8")

    elapsed = time.time() - t0
    print(f"\nExtraction complete in {elapsed:.1f}s")
    print(f"Total files:    {len(extracted_meta)} ({total_bytes / (1024 * 1024):.1f} MB)")
    print(f"By bucket:      {dict(bucket_counts)}")
    print(f"With alpha:     {sum(alpha_counts.values())} ({dict(alpha_counts)})")
    res_order = ["<=16", "17-64", "65-128", "129-256", "257-512", "513-1024", ">1024"]
    print("By max dim:    ", {k: res_hist[k] for k in res_order if res_hist[k]})
    if unreadable:
        print(f"Unreadable ({len(unreadable)}):")
        for u in unreadable[:20]:
            print(f"  - {u}")
    print(f"Manifest:       {manifest_path}")
    return 0


def load_spandrel_model(model_path: str):
    import torch
    from spandrel import ImageModelDescriptor, ModelLoader

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model = ModelLoader().load_from_file(model_path)
    if not isinstance(model, ImageModelDescriptor):
        raise RuntimeError(f"Unsupported model descriptor: {type(model)}")
    model.to(device).eval()
    return model, device


def _spandrel_infer(rgb: Image.Image, model, device) -> Image.Image:
    import numpy as np
    import torch

    arr = np.asarray(rgb, dtype=np.float32) / 255.0
    tensor = torch.from_numpy(arr).permute(2, 0, 1).unsqueeze(0).to(device)
    with torch.inference_mode():
        if device.type == "cuda":
            with torch.amp.autocast("cuda", dtype=torch.float16):
                out = model(tensor)
        else:
            out = model(tensor)
    out_arr = out.squeeze(0).permute(1, 2, 0).clamp(0, 1).float().cpu().numpy()
    return Image.fromarray((out_arr * 255.0 + 0.5).astype(np.uint8), mode="RGB")


def upscale_rgb_spandrel(rgb: Image.Image, model, device, tile: int = 512) -> Image.Image:
    import torch

    try:
        return _spandrel_infer(rgb, model, device)
    except torch.OutOfMemoryError:
        if device.type == "cuda":
            torch.cuda.empty_cache()
        w, h = rgb.size
        if max(w, h) <= 128:
            raise
        # 2x2 quadrant tiling with 16px overlap to handle large textures safely
        pad = 16
        mx, my = w // 2, h // 2
        tiles = [
            (0, 0, min(w, mx + pad), min(h, my + pad), 0, 0, mx, my),
            (max(0, mx - pad), 0, w, min(h, my + pad), mx, 0, w, my),
            (0, max(0, my - pad), min(w, mx + pad), h, 0, my, mx, h),
            (max(0, mx - pad), max(0, my - pad), w, h, mx, my, w, h),
        ]
        # Infer scale from the first tile
        x0, y0, x1, y1, dx0, dy0, dx1, dy1 = tiles[0]
        first = _spandrel_infer(rgb.crop((x0, y0, x1, y1)), model, device)
        scale = first.width / float(x1 - x0)
        canvas = Image.new("RGB", (int(round(w * scale)), int(round(h * scale))))
        for idx, (tx0, ty0, tx1, ty1, ox0, oy0, ox1, oy1) in enumerate(tiles):
            up = first if idx == 0 else _spandrel_infer(rgb.crop((tx0, ty0, tx1, ty1)), model, device)
            cx0 = int(round((ox0 - tx0) * scale))
            cy0 = int(round((oy0 - ty0) * scale))
            cx1 = int(round((ox1 - tx0) * scale))
            cy1 = int(round((oy1 - ty0) * scale))
            canvas.paste(up.crop((cx0, cy0, cx1, cy1)), (int(round(ox0 * scale)), int(round(oy0 * scale))))
        if device.type == "cuda":
            torch.cuda.empty_cache()
        return canvas


def upscale_rgb_ncnn(rgb: Image.Image, ncnn_exe: str, model_name: str, scale: int) -> Image.Image:
    with tempfile.TemporaryDirectory() as tmp:
        in_p = Path(tmp) / "in.png"
        out_p = Path(tmp) / "out.png"
        rgb.save(in_p)
        cmd = [ncnn_exe, "-i", str(in_p), "-o", str(out_p), "-s", str(scale)]
        if model_name:
            cmd += ["-n", model_name]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(f"ncnn failed: {res.stderr.strip() or res.stdout.strip()}")
        with Image.open(out_p) as im:
            return im.convert("RGB").copy()


def clamp_max_size(img: Image.Image, max_size: int) -> Image.Image:
    if max_size <= 0:
        return img
    w, h = img.size
    if max(w, h) <= max_size:
        return img
    ratio = max_size / float(max(w, h))
    nw = max(1, int(round(w * ratio)))
    nh = max(1, int(round(h * ratio)))
    return img.resize((nw, nh), Image.Resampling.LANCZOS)


def save_preserving_format(img: Image.Image, out_path: Path, ext: str, has_alpha: bool) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if ext in (".jpg", ".jpeg"):
        img.convert("RGB").save(out_path, format="JPEG", quality=95, subsampling=0)
    elif ext == ".tga":
        if has_alpha:
            img.convert("RGBA").save(out_path, format="TGA", compression="tga_rle")
        else:
            img.convert("RGB").save(out_path, format="TGA", compression="tga_rle")
    elif ext == ".png":
        img.save(out_path, format="PNG")
    else:
        img.save(out_path)


def cmd_upscale(args: argparse.Namespace) -> int:
    manifest_path = Path(args.manifest)
    if not manifest_path.is_file():
        sys.exit(f"ERROR: Manifest not found at {manifest_path}. Run 'extract' first.")

    meta = json.loads(manifest_path.read_text(encoding="utf-8"))
    raw_dir = Path(args.raw_dir)
    out_dir = Path(args.out_dir)

    selected = []
    flt = args.filter.lower().replace("\\", "/") if args.filter else None
    for item in meta:
        b = item["bucket"]
        if b == "skip":
            continue
        if args.bucket != "all" and b != args.bucket:
            continue
        if flt and flt not in item["path"].lower():
            continue
        selected.append(item)

    if not selected:
        print("No images matched the selected bucket/filter.")
        return 0

    backend = args.backend
    model = device = None
    if backend == "spandrel":
        if not args.model:
            sys.exit("ERROR: --model <path/to/model.pth> is required for --backend spandrel")
        model, device = load_spandrel_model(args.model)
        print(f"Loaded spandrel model on {device}: {args.model}")
    elif backend == "ncnn":
        if not args.ncnn_exe:
            sys.exit("ERROR: --ncnn-exe <path/to/realesrgan-ncnn-vulkan.exe> is required for --backend ncnn")

    print(f"Selected {len(selected)} images (bucket={args.bucket}, filter={args.filter}, backend={backend}, scale={args.scale}, max_size={args.max_size})")

    done = skipped = failed = 0
    t0 = time.time()
    errors: list[str] = []

    for idx, item in enumerate(selected, 1):
        rel = item["path"]
        src_path = raw_dir / Path(rel)
        dst_path = out_dir / Path(rel)
        if not args.no_resume and dst_path.is_file():
            skipped += 1
            continue

        try:
            with Image.open(src_path) as im:
                im.load()
                has_alpha = bool(item["has_alpha"])
                if has_alpha:
                    rgba = im.convert("RGBA")
                    rgb = rgba.convert("RGB")
                    alpha = rgba.getchannel("A")
                else:
                    rgb = im.convert("RGB")
                    alpha = None

                if backend == "spandrel":
                    up_rgb = upscale_rgb_spandrel(rgb, model, device)
                elif backend == "ncnn":
                    up_rgb = upscale_rgb_ncnn(rgb, args.ncnn_exe, args.model or "", args.scale)
                else:  # lanczos
                    nw, nh = rgb.width * args.scale, rgb.height * args.scale
                    up_rgb = rgb.resize((nw, nh), Image.Resampling.LANCZOS)

                up_rgb = clamp_max_size(up_rgb, args.max_size)

                if alpha is not None:
                    up_a = alpha.resize(up_rgb.size, Image.Resampling.LANCZOS)
                    out_img = up_rgb.convert("RGBA")
                    out_img.putalpha(up_a)
                else:
                    out_img = up_rgb

                save_preserving_format(out_img, dst_path, item["ext"], has_alpha)
                done += 1
        except Exception as exc:
            failed += 1
            errors.append(f"{rel}: {exc}")

        if idx % 50 == 0 or idx == len(selected):
            elapsed = time.time() - t0
            rate = max(done, 1) / max(elapsed, 1e-3)
            remaining = len(selected) - idx
            eta = remaining / rate if rate > 0 else 0
            print(f"  [{idx}/{len(selected)}] done={done} skipped={skipped} failed={failed} elapsed={elapsed:.1f}s eta={eta:.1f}s")

    print(f"\nFinished: done={done}, skipped={skipped}, failed={failed} in {time.time() - t0:.1f}s")
    if errors:
        print(f"Errors ({len(errors)}):")
        for e in errors[:20]:
            print(f"  - {e}")
    return 0


def cmd_pack(args: argparse.Namespace) -> int:
    in_dir = Path(args.in_dir)
    out_pk3 = Path(args.out)

    if not in_dir.is_dir():
        sys.exit(f"ERROR: Upscaled directory not found: {in_dir}")

    files = sorted(p for p in in_dir.rglob("*") if p.is_file())
    if not files:
        sys.exit(f"ERROR: No files found in {in_dir} to pack.")

    out_pk3.parent.mkdir(parents=True, exist_ok=True)
    tmp_pk3 = out_pk3.with_suffix(".pk3.tmp")
    t0 = time.time()
    with zipfile.ZipFile(tmp_pk3, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1) as zf:
        for f in files:
            arcname = f.relative_to(in_dir).as_posix()
            zf.write(f, arcname=arcname)
    tmp_pk3.replace(out_pk3)

    size_mb = out_pk3.stat().st_size / (1024 * 1024)
    print(f"Packed {len(files)} files into {out_pk3} ({size_mb:.1f} MB) in {time.time() - t0:.1f}s")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Elite Force HD texture pack pipeline")
    sub = p.add_subparsers(dest="command", required=True)

    pe = sub.add_parser("extract", help="Extract textures from BaseEF pak*.pk3 and write manifest.json")
    pe.add_argument("--base-ef", default=str(BASE_EF))
    pe.add_argument("--raw-dir", default=str(RAW_DIR))
    pe.add_argument("--manifest", default=str(MANIFEST_PATH))
    pe.set_defaults(func=cmd_extract)

    pu = sub.add_parser("upscale", help="Upscale extracted textures into hd_pack/upscaled/")
    pu.add_argument("--bucket", choices=["world", "models", "ui", "all"], default="world")
    pu.add_argument("--filter", default=None, help="Substring filter on relative path (e.g. textures/voyager)")
    pu.add_argument("--scale", type=int, default=4)
    pu.add_argument("--max-size", type=int, default=2048)
    pu.add_argument("--backend", choices=["spandrel", "ncnn", "lanczos"], default="lanczos")
    pu.add_argument("--model", default=None, help="Model weights path (spandrel) or model name (ncnn)")
    pu.add_argument("--ncnn-exe", default=None, help="Path to realesrgan-ncnn-vulkan executable")
    pu.add_argument("--no-resume", action="store_true")
    pu.add_argument("--raw-dir", default=str(RAW_DIR))
    pu.add_argument("--out-dir", default=str(UPSCALED_DIR))
    pu.add_argument("--manifest", default=str(MANIFEST_PATH))
    pu.set_defaults(func=cmd_upscale)

    pp = sub.add_parser("pack", help="Pack hd_pack/upscaled/ into a .pk3 override archive")
    pp.add_argument("--in-dir", default=str(UPSCALED_DIR))
    pp.add_argument("--out", default=str(DEFAULT_OUT_PK3))
    pp.set_defaults(func=cmd_pack)

    return p


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
