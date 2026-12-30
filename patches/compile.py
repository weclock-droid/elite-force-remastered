#!/usr/bin/env python3
"""Cross-platform SPIR-V shader compiler for AwayTeamEF renderervk.

Mirrors compile.bat exactly (all 75 SPIR-V arrays) and writes
spirv/shader_data.c directly in the format expected by vk.c.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SPIRV_DIR = HERE / "spirv"
OUT_FILE = SPIRV_DIR / "shader_data.c"
TMP_SPV = SPIRV_DIR / "data.spv"


def find_glslang() -> str:
    env_sdk = os.environ.get("VULKAN_SDK")
    candidates = []
    if env_sdk:
        candidates.append(str(Path(env_sdk) / "Bin" / "glslangValidator.exe"))
        candidates.append(str(Path(env_sdk) / "bin" / "glslangValidator"))
    found = shutil.which("glslangValidator")
    if found:
        candidates.append(found)
    candidates.append(r"C:\msys64\clang64\bin\glslangValidator.exe")
    for c in candidates:
        if c and Path(c).is_file():
            return c
    sys.exit("ERROR: glslangValidator not found. Install shaderc or set VULKAN_SDK.")


def format_hex_array(data: bytes, name: str) -> str:
    line_length = 16
    parts = [f"const unsigned char {name}[{len(data)}] = {{\n\t"]
    last = len(data) - 1
    for i, b in enumerate(data):
        parts.append(f"0x{b:02X}")
        if i != last:
            if (i + 1) % line_length:
                parts.append(", ")
            else:
                parts.append(",\n\t")
    parts.append("\n};\n")
    return "".join(parts)


def compile_shader(glslang: str, stage: str, src: str, defines: list[str], out_name: str, chunks: list[str]) -> None:
    cmd = [glslang, "-S", stage, "-V", "-o", str(TMP_SPV), str(HERE / src), *defines]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        sys.stderr.write(f"FAILED: {' '.join(cmd)}\n")
        if res.stdout:
            sys.stderr.write(res.stdout + "\n")
        if res.stderr:
            sys.stderr.write(res.stderr + "\n")
        if TMP_SPV.exists():
            TMP_SPV.unlink()
        sys.exit(res.returncode)
    data = TMP_SPV.read_bytes()
    TMP_SPV.unlink()
    chunks.append(format_hex_array(data, out_name))


def main() -> int:
    glslang = find_glslang()
    SPIRV_DIR.mkdir(parents=True, exist_ok=True)
    if TMP_SPV.exists():
        TMP_SPV.unlink()

    chunks: list[str] = []

    # Individual shaders (sorted alphabetically to match predictable order)
    for p in sorted(HERE.glob("*.vert")):
        compile_shader(glslang, "vert", p.name, [], f"{p.stem}_vert_spv", chunks)

    for p in sorted(HERE.glob("*.frag")):
        compile_shader(glslang, "frag", p.name, [], f"{p.stem}_frag_spv", chunks)

    # Lighting shader variations
    light_specs = [
        ("vert", "light_vert.tmpl", [], "vert_light"),
        ("vert", "light_vert.tmpl", ["-DUSE_FOG"], "vert_light_fog"),
        ("frag", "light_frag.tmpl", [], "frag_light"),
        ("frag", "light_frag.tmpl", ["-DUSE_FOG"], "frag_light_fog"),
        ("frag", "light_frag.tmpl", ["-DUSE_LINE"], "frag_light_line"),
        ("frag", "light_frag.tmpl", ["-DUSE_LINE", "-DUSE_FOG"], "frag_light_line_fog"),
    ]
    for stage, src, defs, name in light_specs:
        compile_shader(glslang, stage, src, defs, name, chunks)

    # Generic vertex shader variations
    gen_vert_specs = [
        ([], "vert_tx0"),
        (["-DUSE_FOG"], "vert_tx0_fog"),
        (["-DUSE_ENV"], "vert_tx0_env"),
        (["-DUSE_FOG", "-DUSE_ENV"], "vert_tx0_env_fog"),
        (["-DUSE_CLX_IDENT"], "vert_tx0_ident1"),
        (["-DUSE_CLX_IDENT", "-DUSE_FOG"], "vert_tx0_ident1_fog"),
        (["-DUSE_CLX_IDENT", "-DUSE_ENV"], "vert_tx0_ident1_env"),
        (["-DUSE_CLX_IDENT", "-DUSE_FOG", "-DUSE_ENV"], "vert_tx0_ident1_env_fog"),
        (["-DUSE_FIXED_COLOR"], "vert_tx0_fixed"),
        (["-DUSE_FIXED_COLOR", "-DUSE_FOG"], "vert_tx0_fixed_fog"),
        (["-DUSE_FIXED_COLOR", "-DUSE_ENV"], "vert_tx0_fixed_env"),
        (["-DUSE_FIXED_COLOR", "-DUSE_FOG", "-DUSE_ENV"], "vert_tx0_fixed_env_fog"),
        (["-DUSE_TX1"], "vert_tx1"),
        (["-DUSE_TX1", "-DUSE_FOG"], "vert_tx1_fog"),
        (["-DUSE_TX1", "-DUSE_ENV"], "vert_tx1_env"),
        (["-DUSE_TX1", "-DUSE_FOG", "-DUSE_ENV"], "vert_tx1_env_fog"),
        (["-DUSE_CLX_IDENT", "-DUSE_TX1"], "vert_tx1_ident1"),
        (["-DUSE_CLX_IDENT", "-DUSE_TX1", "-DUSE_FOG"], "vert_tx1_ident1_fog"),
        (["-DUSE_CLX_IDENT", "-DUSE_TX1", "-DUSE_ENV"], "vert_tx1_ident1_env"),
        (["-DUSE_CLX_IDENT", "-DUSE_TX1", "-DUSE_FOG", "-DUSE_ENV"], "vert_tx1_ident1_env_fog"),
        (["-DUSE_FIXED_COLOR", "-DUSE_TX1"], "vert_tx1_fixed"),
        (["-DUSE_FIXED_COLOR", "-DUSE_TX1", "-DUSE_FOG"], "vert_tx1_fixed_fog"),
        (["-DUSE_FIXED_COLOR", "-DUSE_TX1", "-DUSE_ENV"], "vert_tx1_fixed_env"),
        (["-DUSE_FIXED_COLOR", "-DUSE_TX1", "-DUSE_FOG", "-DUSE_ENV"], "vert_tx1_fixed_env_fog"),
        (["-DUSE_CL1", "-DUSE_TX1"], "vert_tx1_cl"),
        (["-DUSE_CL1", "-DUSE_TX1", "-DUSE_FOG"], "vert_tx1_cl_fog"),
        (["-DUSE_CL1", "-DUSE_TX1", "-DUSE_ENV"], "vert_tx1_cl_env"),
        (["-DUSE_CL1", "-DUSE_TX1", "-DUSE_ENV", "-DUSE_FOG"], "vert_tx1_cl_env_fog"),
        (["-DUSE_TX2"], "vert_tx2"),
        (["-DUSE_TX2", "-DUSE_FOG"], "vert_tx2_fog"),
        (["-DUSE_TX2", "-DUSE_ENV"], "vert_tx2_env"),
        (["-DUSE_TX2", "-DUSE_ENV", "-DUSE_FOG"], "vert_tx2_env_fog"),
        (["-DUSE_CL2", "-DUSE_TX2"], "vert_tx2_cl"),
        (["-DUSE_CL2", "-DUSE_TX2", "-DUSE_FOG"], "vert_tx2_cl_fog"),
        (["-DUSE_CL2", "-DUSE_TX2", "-DUSE_ENV"], "vert_tx2_cl_env"),
        (["-DUSE_CL2", "-DUSE_TX2", "-DUSE_ENV", "-DUSE_FOG"], "vert_tx2_cl_env_fog"),
    ]
    for defs, name in gen_vert_specs:
        compile_shader(glslang, "vert", "gen_vert.tmpl", defs, name, chunks)

    # Generic fragment shader variations
    gen_frag_specs = [
        (["-DUSE_ATEST"], "frag_tx0"),
        (["-DUSE_ATEST", "-DUSE_FOG"], "frag_tx0_fog"),
        (["-DUSE_CLX_IDENT", "-DUSE_ATEST"], "frag_tx0_ident1"),
        (["-DUSE_CLX_IDENT", "-DUSE_ATEST", "-DUSE_FOG"], "frag_tx0_ident1_fog"),
        (["-DUSE_FIXED_COLOR", "-DUSE_ATEST"], "frag_tx0_fixed"),
        (["-DUSE_FIXED_COLOR", "-DUSE_ATEST", "-DUSE_FOG"], "frag_tx0_fixed_fog"),
        (["-DUSE_ENT_COLOR", "-DUSE_ATEST"], "frag_tx0_ent"),
        (["-DUSE_ENT_COLOR", "-DUSE_ATEST", "-DUSE_FOG"], "frag_tx0_ent_fog"),
        (["-DUSE_CLX_IDENT", "-DUSE_ATEST", "-DUSE_DF"], "frag_tx0_df"),
        (["-DUSE_TX1"], "frag_tx1"),
        (["-DUSE_TX1", "-DUSE_FOG"], "frag_tx1_fog"),
        (["-DUSE_CLX_IDENT", "-DUSE_TX1"], "frag_tx1_ident1"),
        (["-DUSE_CLX_IDENT", "-DUSE_TX1", "-DUSE_FOG"], "frag_tx1_ident1_fog"),
        (["-DUSE_FIXED_COLOR", "-DUSE_TX1"], "frag_tx1_fixed"),
        (["-DUSE_FIXED_COLOR", "-DUSE_TX1", "-DUSE_FOG"], "frag_tx1_fixed_fog"),
        (["-DUSE_CL1", "-DUSE_TX1"], "frag_tx1_cl"),
        (["-DUSE_CL1", "-DUSE_TX1", "-DUSE_FOG"], "frag_tx1_cl_fog"),
        (["-DUSE_TX2"], "frag_tx2"),
        (["-DUSE_TX2", "-DUSE_FOG"], "frag_tx2_fog"),
        (["-DUSE_CL2", "-DUSE_TX2"], "frag_tx2_cl"),
        (["-DUSE_CL2", "-DUSE_TX2", "-DUSE_FOG"], "frag_tx2_cl_fog"),
    ]
    for defs, name in gen_frag_specs:
        compile_shader(glslang, "frag", "gen_frag.tmpl", defs, name, chunks)

    OUT_FILE.write_text("".join(chunks), encoding="utf-8")
    print(f"Compiled {len(chunks)} SPIR-V shaders to {OUT_FILE} using {glslang}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
