import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from scripts import convert_pet


class ConvertPetTests(unittest.TestCase):
    def make_atlas(self, path: Path) -> None:
        atlas = Image.new(
            "RGBA",
            (convert_pet.ATLAS_WIDTH, convert_pet.ATLAS_HEIGHT),
            (0, 0, 0, 0),
        )
        atlas.paste(
            Image.new("RGBA", (convert_pet.CELL_WIDTH, convert_pet.CELL_HEIGHT), (255, 0, 0, 255)),
            (0, 0),
        )
        atlas.paste(
            Image.new("RGBA", (convert_pet.CELL_WIDTH, convert_pet.CELL_HEIGHT), (0, 255, 0, 255)),
            (convert_pet.CELL_WIDTH, 0),
        )
        atlas.save(path)

    def test_convert_atlas_writes_rgb565_frames_and_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as temp_raw:
            temp = Path(temp_raw)
            atlas = temp / "atlas.png"
            output = temp / "data"
            self.make_atlas(atlas)

            manifest = convert_pet.convert_atlas(atlas, output, pet_id="xiaolan")

            self.assertEqual(manifest["petId"], "xiaolan")
            self.assertEqual(manifest["source"], "atlas.png")
            self.assertEqual(manifest["frameWidth"], convert_pet.OUTPUT_FRAME_WIDTH)
            self.assertEqual(manifest["frameHeight"], convert_pet.OUTPUT_FRAME_HEIGHT)
            self.assertEqual(manifest["states"][0]["name"], "idle")
            self.assertEqual(manifest["states"][0]["frameCount"], 6)
            self.assertEqual(manifest["states"][0]["durationsMs"], [280, 110, 110, 140, 140, 320])

            manifest_path = output / "pet" / "manifest.json"
            self.assertTrue(manifest_path.exists())
            self.assertEqual(json.loads(manifest_path.read_text())["petId"], "xiaolan")
            self.assertFalse(Path(json.loads(manifest_path.read_text())["source"]).is_absolute())

            idle_0 = output / "pet" / "idle_00.rgb565"
            idle_1 = output / "pet" / "idle_01.rgb565"
            expected_size = convert_pet.OUTPUT_FRAME_WIDTH * convert_pet.OUTPUT_FRAME_HEIGHT * 2
            self.assertEqual(idle_0.stat().st_size, expected_size)
            self.assertEqual(idle_1.stat().st_size, expected_size)
            self.assertEqual(idle_0.read_bytes()[:2], b"\x00\xf8")
            self.assertEqual(idle_1.read_bytes()[:2], b"\xe0\x07")

    def test_convert_atlas_rejects_wrong_sized_source(self) -> None:
        with tempfile.TemporaryDirectory() as temp_raw:
            temp = Path(temp_raw)
            bad = temp / "bad.png"
            Image.new("RGBA", (64, 64), (0, 0, 0, 0)).save(bad)

            with self.assertRaisesRegex(ValueError, "expected 1536x1872"):
                convert_pet.convert_atlas(bad, temp / "data", pet_id="bad")


if __name__ == "__main__":
    unittest.main()
