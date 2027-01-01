"""Exercise the production USB file transaction using local temporary folders."""
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
LOCAL_ZIG = ROOT / ".tools/ziglang/zig.exe"
ZIG = Path(os.environ.get("SNOWYDAY_ZIG", LOCAL_ZIG)).resolve()
BUILD = ROOT / ".build"
RUNTIME = Path(os.environ.get("SNOWYDAY_USB_RUNTIME", ROOT)).resolve()
PROJECTS = Path(os.environ.get("SNOWYDAY_TEST_PROJECTS", ROOT / "projects"))


def with_crc(data):
    # The device uses a different polynomial from zlib's CRC32.
    words = []
    for i in range(256):
        value = i << 24
        for _ in range(8):
            value = ((value << 1) ^ (0x04C10DB7 if value & 0x80000000 else 0)) & 0xffffffff
        words.append(value)
    crc = 0
    for b in memoryview(data)[:-4]:
        crc = ((crc << 8) & 0xffffffff) ^ words[(crc >> 24)^b]
    return bytes(data[:-4]) + crc.to_bytes(4, "little")


@unittest.skipUnless(os.name == "nt" and ZIG.is_file(), "Requires the Windows C toolchain")
class NativeUSB(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        BUILD.mkdir(exist_ok=True)
        tools = tempfile.TemporaryDirectory(dir=BUILD)
        cls.addClassCleanup(tools.cleanup)
        cls.exe = Path(tools.name) / "test-native-usb.exe"
        image = bytearray(11534340)
        image[16:24] = b"Rockchip"
        struct.pack_into("<I", image, 500, 10862592)
        image[504:512] = b"RKnanoFW"
        image[10862592:10862592+512] = image[:512]
        cls.valid_image = with_crc(image)
        env = dict(os.environ, ZIG_GLOBAL_CACHE_DIR=str(BUILD/"zig-cache"),
                   ZIG_LOCAL_CACHE_DIR=str(BUILD/"zig-local"))
        subprocess.run([ZIG, "cc", "-std=c11", "-Werror", "-Wall", "-Wextra", "-O2",
                        "tests/native_usb.c", "core/vendor/cJSON.c", "-lbcrypt", "-o", cls.exe],
                       check=True, cwd=ROOT, env=env)

    def setUp(self):
        work = tempfile.TemporaryDirectory(dir=BUILD)
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.job = self.root / ".mock-job"
        self.target = self.root / ".mock-device"
        self.job.mkdir()
        self.target.mkdir()
        self.image = "NANOV300.IMG"
        self.boot = "SNOWBOOT.BIN"
        # Use synthetic data. No firmware, USB access or player is required.
        self.new = {self.image: self.valid_image,
                    self.boot: struct.pack("<4sII",b"SDB1",2,33).ljust(1536,b"\x02")}
        for name, data in self.new.items():
            (self.job / name).write_bytes(data)
            (self.target / name).write_bytes(b"previous " + name.encode())

    def exercise(self, mode, error=None):
        result = subprocess.run([self.exe, mode, *(hashlib.sha256(v).hexdigest() for v in self.new.values())],
                                cwd=self.root, capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 10 if error else 0, result.stderr + result.stdout)
        if error:
            self.assertIn(error, result.stdout)
        if mode != "collision":
            self.assertEqual(set(p.name for p in self.target.iterdir()), set(self.new))
        for name, data in self.new.items():
            before = b"previous " + name.encode()
            replaced = mode in ("pair", "first") or (mode == "short" and name == self.image)
            self.assertEqual((self.target/name).read_bytes(), data if replaced else before)
            if mode != "first" and (replaced or mode in ("failed-image","bad-image","late-boot","locked-boot")):
                pattern = "previous-device-image-*.IMG" if name == self.image else "previous-*-SNOWBOOT.BIN"
                self.assertEqual([p.read_bytes() for p in self.job.glob(pattern)], [before])

    def test_verified_pair_and_both_backups(self):
        self.exercise("pair")

    def check_saved_project(self, filename, count):
        from native_packages import session, check_image, check_stream
        source = PROJECTS / (filename + ".snowyday")
        if not source.is_file() or not (RUNTIME / "core/snowyday-core.exe").is_file():
            self.skipTest("Requires a local saved project and native service")
        project = json.loads(source.read_bytes())
        # This loopback session is used only to compile. The transfer is run
        # separately in a binary with no drive enumeration code.
        with session(RUNTIME, self.root) as client:
            state = client.api("/api/state")
            ticket, manifest = client.build(project, self.root / "output")
        self.job = self.root / ".mock-job"
        for name in self.new:
            self.new[name] = (self.root / "output" / ticket / name).read_bytes()
            (self.job / name).write_bytes(self.new[name])
        self.exercise("pair")
        self.assertEqual(manifest["externalBoot"]["frames"], count)
        check_stream((self.target/self.boot).read_bytes(), project["intro"],
                     project["animationFps"]["boot"], manifest["externalBoot"])
        check_image((self.target/self.image).read_bytes(), manifest, project,
                    state["screensaverDefault"], True)

    def test_saved_6702_frame_pair(self):
        self.check_saved_project("Boot-6702", 6702)

    def test_saved_6528_frame_pair(self):
        self.check_saved_project("Boot-6528-previous", 6528)

    def test_first_transfer_stages_both_without_backups(self):
        for name in self.new:
            (self.target/name).unlink()
        self.exercise("first")
        self.assertFalse(list(self.job.glob("previous-*")))

    def test_two_file_transfer_with_full_6702_frame_sidecar(self):
        self.new[self.boot] = struct.pack("<4sII", b"SDB1", 6702, 20).ljust(6703*512, b"\x02")
        (self.job/self.boot).write_bytes(self.new[self.boot])
        self.exercise("pair")

    def test_incorrect_frame_count_rejected_even_if_hash_matches(self):
        self.new[self.boot] = struct.pack("<4sII", b"SDB1", 6702, 20).ljust(1024, b"\x02")
        (self.job/self.boot).write_bytes(self.new[self.boot])
        self.exercise("invalid", "Animation changed")
        self.assertFalse(list(self.job.glob("previous-*")))

    def test_short_build_leaves_existing_sidecar_alone(self):
        self.exercise("short")

    def test_stale_volume_rejected(self):
        self.exercise("stale", "disconnected or changed")

    def test_space_includes_both_files_and_margin(self):
        self.exercise("full", "Not enough free space")

    def test_tampered_boot_rejected_before_staging(self):
        (self.job/self.boot).write_bytes(b"bad")
        self.exercise("invalid", "Animation changed")
        self.assertFalse(list(self.job.glob("previous-*")))

    def test_tampered_firmware_rejected_before_staging(self):
        (self.job/self.image).write_bytes(b"bad")
        self.exercise("invalid", "Generated image changed")
        self.assertFalse(list(self.job.glob("previous-*")))

    def test_failed_second_rename_restores_both_files(self):
        self.exercise("failed-image", "Could not publish")

    def test_locked_previous_animation_restores_previous_image(self):
        self.exercise("locked-boot", "Could not replace")

    def test_final_image_readback_failure_restores_pair(self):
        self.exercise("bad-image", "readback verification failed")

    def test_final_sidecar_readback_failure_restores_pair(self):
        self.exercise("late-boot", "readback verification failed")

    def test_damaged_crc_with_matching_hash_rejected(self):
        self.new[self.image] = self.valid_image[:-4] + bytes(4)
        (self.job/self.image).write_bytes(self.new[self.image])
        self.exercise("invalid", "Generated image changed")
        self.assertFalse(list(self.job.glob("previous-*")))

    def test_damaged_header_copy_with_valid_crc_and_hash_rejected(self):
        image = bytearray(self.valid_image)
        image[10862592] ^= 1
        self.new[self.image] = with_crc(image)
        (self.job/self.image).write_bytes(self.new[self.image])
        self.exercise("invalid", "Generated image changed")
        self.assertFalse(list(self.job.glob("previous-*")))

    def test_collision_preserves_preexisting_temp_file(self):
        file = self.target / ".snowyday-collision.tmp"
        file.write_bytes(b"existing")
        self.exercise("collision")
        self.assertEqual(file.read_bytes(), b"existing")


if __name__ == "__main__":
    unittest.main(verbosity=2)
