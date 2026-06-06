#!/usr/bin/env python3
"""把 Codex 宠物图集转换成 StopWatch 固件可顺序读取的 RGB565 帧。"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

COLUMNS = 8
ROWS = 9
CELL_WIDTH = 192
CELL_HEIGHT = 208
ATLAS_WIDTH = COLUMNS * CELL_WIDTH
ATLAS_HEIGHT = ROWS * CELL_HEIGHT
OUTPUT_FRAME_WIDTH = 104
OUTPUT_FRAME_HEIGHT = 113


@dataclass(frozen=True)
class StateSpec:
    name: str
    row: int
    durations_ms: tuple[int, ...]


STATE_SPECS: tuple[StateSpec, ...] = (
    StateSpec("idle", 0, (280, 110, 110, 140, 140, 320)),
    StateSpec("running-right", 1, (120, 120, 120, 120, 120, 120, 120, 220)),
    StateSpec("running-left", 2, (120, 120, 120, 120, 120, 120, 120, 220)),
    StateSpec("waving", 3, (140, 140, 140, 280)),
    StateSpec("jumping", 4, (140, 140, 140, 140, 280)),
    StateSpec("failed", 5, (140, 140, 140, 140, 140, 140, 140, 240)),
    StateSpec("waiting", 6, (150, 150, 150, 150, 150, 260)),
    StateSpec("running", 7, (120, 120, 120, 120, 120, 220)),
    StateSpec("review", 8, (150, 150, 150, 150, 150, 280)),
)


def rgb_to_rgb565(value: tuple[int, int, int]) -> int:
    red, green, blue = value
    return ((red & 0xF8) << 8) | ((green & 0xFC) << 3) | (blue >> 3)


def frame_to_rgb565_bytes(frame: Image.Image) -> bytes:
    rgba = frame.convert("RGBA").resize(
        (OUTPUT_FRAME_WIDTH, OUTPUT_FRAME_HEIGHT),
        Image.Resampling.LANCZOS,
    )
    background = Image.new("RGBA", rgba.size, (0, 0, 0, 255))
    background.alpha_composite(rgba)
    rgb = background.convert("RGB")

    out = bytearray(rgb.width * rgb.height * 2)
    offset = 0
    for pixel in rgb.getdata():
        color = rgb_to_rgb565(pixel)
        out[offset] = color & 0xFF
        out[offset + 1] = color >> 8
        offset += 2
    return bytes(out)


def crop_frame(atlas: Image.Image, row: int, column: int) -> Image.Image:
    left = column * CELL_WIDTH
    top = row * CELL_HEIGHT
    return atlas.crop((left, top, left + CELL_WIDTH, top + CELL_HEIGHT))


def validate_atlas(atlas: Image.Image) -> None:
    if atlas.size != (ATLAS_WIDTH, ATLAS_HEIGHT):
        raise ValueError(
            f"expected {ATLAS_WIDTH}x{ATLAS_HEIGHT} Codex pet atlas, got "
            f"{atlas.width}x{atlas.height}"
        )


def clean_generated_assets(pet_dir: Path) -> None:
    pet_dir.mkdir(parents=True, exist_ok=True)
    for path in pet_dir.glob("*.rgb565"):
        path.unlink()
    manifest = pet_dir / "manifest.json"
    if manifest.exists():
        manifest.unlink()


def convert_atlas(source: Path, output_dir: Path, *, pet_id: str) -> dict[str, object]:
    source = Path(source).expanduser().resolve()
    output_dir = Path(output_dir).expanduser().resolve()
    pet_dir = output_dir / "pet"

    with Image.open(source) as opened:
        atlas = opened.convert("RGBA")
    validate_atlas(atlas)
    clean_generated_assets(pet_dir)

    states: list[dict[str, object]] = []
    for spec in STATE_SPECS:
        files: list[str] = []
        for column in range(len(spec.durations_ms)):
            frame = crop_frame(atlas, spec.row, column)
            file_name = f"{spec.name}_{column:02d}.rgb565"
            (pet_dir / file_name).write_bytes(frame_to_rgb565_bytes(frame))
            files.append(f"/pet/{file_name}")
        states.append(
            {
                "name": spec.name,
                "row": spec.row,
                "frameCount": len(spec.durations_ms),
                "durationsMs": list(spec.durations_ms),
                "files": files,
            }
        )

    manifest: dict[str, object] = {
        "petId": pet_id,
        "source": source.name,
        "frameWidth": OUTPUT_FRAME_WIDTH,
        "frameHeight": OUTPUT_FRAME_HEIGHT,
        "format": "rgb565-le",
        "background": "black",
        "states": states,
    }
    (pet_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source",
        default="~/.codex/pets/xiaolan/spritesheet.webp",
        help="Codex 宠物 spritesheet.webp 路径。",
    )
    parser.add_argument(
        "--output-dir",
        default="data",
        help="PlatformIO data 目录，脚本会写入 output-dir/pet。",
    )
    parser.add_argument("--pet-id", default="xiaolan")
    args = parser.parse_args()

    manifest = convert_atlas(Path(args.source), Path(args.output_dir), pet_id=args.pet_id)
    total_frames = sum(int(state["frameCount"]) for state in manifest["states"])
    print(
        f"converted {manifest['petId']}: {total_frames} frames, "
        f"{manifest['frameWidth']}x{manifest['frameHeight']}, "
        f"output={Path(args.output_dir).resolve() / 'pet'}"
    )


if __name__ == "__main__":
    main()
