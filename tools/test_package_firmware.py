import json
from pathlib import Path
import tempfile
import unittest

from package_firmware import build_merge_command, load_flash_layout, safe_name


class PackageFirmwareTests(unittest.TestCase):
    def test_safe_name_removes_path_characters(self):
        self.assertEqual(safe_name("v1.2.3/test"), "v1.2.3-test")
        with self.assertRaises(ValueError):
            safe_name("///")

    def test_layout_is_ordered_by_numeric_offset(self):
        with tempfile.TemporaryDirectory() as temporary:
            build = Path(temporary)
            (build / "app.bin").write_bytes(b"app")
            (build / "boot.bin").write_bytes(b"boot")
            data = {
                "flash_files": {
                    "0x10000": "app.bin",
                    "0x1000": "boot.bin",
                },
                "flash_settings": {
                    "flash_mode": "dio",
                    "flash_size": "2MB",
                    "flash_freq": "40m",
                },
            }
            (build / "flasher_args.json").write_text(json.dumps(data))
            files, settings = load_flash_layout(build)
            command = build_merge_command(
                build, build / "complete.bin", "esp32", files, settings
            )
            self.assertLess(command.index("0x1000"), command.index("0x10000"))
            self.assertIn("--flash_mode", command)
            self.assertIn("2MB", command)

    def test_layout_rejects_file_outside_build_directory(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            build = root / "build"
            build.mkdir()
            (root / "outside.bin").write_bytes(b"secret")
            (build / "flasher_args.json").write_text(
                json.dumps({"flash_files": {"0x1000": "../outside.bin"}})
            )
            with self.assertRaises(ValueError):
                load_flash_layout(build)


if __name__ == "__main__":
    unittest.main()
