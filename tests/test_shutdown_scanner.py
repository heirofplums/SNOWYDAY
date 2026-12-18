"""Hold timing, safety and orientation checks using the V3 physical scanner."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import firmware
import native_v3 as native
import shutdown_scanner as scanner


def build(key, safeguard=True):
    image = firmware.Image(bytes(native.BASE.d))
    scanner.install(image, [], key, safeguard)
    return image


class Player(native.Machine):
    def __init__(self, image, rotated=False):
        super().__init__(27, 0, image)
        self.write32(native.ORIENTATION, int(not rotated))
        self.scan(0)

    def scan(self, mask, count=1):
        self.physical = mask
        events = []
        for _ in range(count):
            self.write32(native.TICKS, self.read32(native.TICKS)+2)
            self.call(scanner.POLL)
            flags = self.read32(native.FLAGS)
            if flags & 1:
                self.write32(native.FLAGS, flags & ~1)
                value = self.read32(native.RAW)
                if value:
                    events.append(value)
        return events


class ShutdownScanner(unittest.TestCase):
    def test_verifier_requires_actual_assignment_and_safeguard(self):
        for key in (scanner.SELECT, 4, 8):
            for safeguard in (False, True):
                with self.subTest(key=key, safeguard=safeguard):
                    image = build(key, safeguard)
                    scanner.verify(image, native, key, safeguard)
                    with self.assertRaises(ValueError):
                        scanner.verify(image, native, key, not safeguard)
                    other = 4 if key == scanner.SELECT else scanner.SELECT
                    with self.assertRaises(ValueError):
                        scanner.verify(image, native, other, safeguard)

    def test_knob_hold_on_release_and_reserved_button_hold_consumed(self):
        m = Player(build(scanner.SELECT))
        for key, threshold in ((scanner.KNOB, 400), (scanner.SELECT, 156)):
            for count in (20, 21, 52, threshold-1):
                with self.subTest(key=key, count=count):
                    self.assertEqual(m.scan(key, count), [0x10000000 | key])
                    self.assertEqual(m.scan(0, 10), [0x20000001] if key == scanner.KNOB else [])
                    self.assertFalse(m.read32(scanner.PENDING) or m.events)

    def test_disabled_emergency_hold_saturates_without_losing_release(self):
        m = Player(build(4, False))
        self.assertEqual(m.scan(1, 1000), [0x10000001])
        self.assertEqual(m.read32(0x0300c068 + 0x3c), scanner.HOLD)
        self.assertEqual(m.scan(0, 4), [0x20000001])
        self.assertFalse(m.events or m.read32(scanner.PENDING))
        m.scan(4, scanner.POWER_HOLD)
        self.assertEqual(m.read32(scanner.PENDING), 2)

    def test_shutdown_and_veto_do_not_also_run_a_hold_or_tap(self):
        image = build(scanner.SELECT)
        for key, threshold in ((1, 400), (scanner.SELECT, 156)):
            for pending in (0, 1, 3):
                with self.subTest(key=key, pending=pending):
                    m = Player(image)
                    m.write32(scanner.PENDING, pending)
                    self.assertEqual(m.scan(key, threshold+15), [0x10000000 | key])
                    self.assertEqual(m.scan(0, 10), [])
                    self.assertEqual(m.read32(scanner.PENDING), pending or 2)
                    self.assertEqual(m.events, [] if pending else [0x1b7])
                    self.assertEqual(m.scan(key, 4), [0x10000000 | key])
                    self.assertEqual(m.scan(0), [0x40000000 | key])

    def test_chords_or_direct_switches_require_a_fresh_press(self):
        image = build(scanner.SELECT)
        for first, second in ((1, 64), (64, 1), (4, 64), (0x41, 1), (64, 0x41), (1, 5)):
            with self.subTest(first=first, second=second):
                m = Player(image)
                m.scan(first, 24)
                m.scan(second, 410)
                m.scan(64, 168)
                self.assertEqual(m.scan(0), [])
                self.assertFalse(m.read32(scanner.PENDING) or m.events)
                m.scan(64, 156)
                self.assertEqual(m.read32(scanner.PENDING), 2)

    def test_rotation_during_hold_cannot_repurpose_it(self):
        image = build(4)
        for key in (4, 8):
            with self.subTest(key=key):
                m = Player(image)
                m.scan(key, 15)
                m.write32(native.ORIENTATION, 0)
                self.assertEqual(m.scan(key, 168), [])
                self.assertEqual(m.scan(0), [])
                self.assertFalse(m.read32(scanner.PENDING) or m.events)
                m.scan(8, 156)
                self.assertEqual(m.read32(scanner.PENDING), 2)

    def test_taps_and_other_key_holds_match_unmodified_scanner(self):
        for key in (scanner.SELECT, 4, 8):
            image = build(key)
            for rotated in (False, True):
                target = key ^ 12 if key != scanner.SELECT and rotated else key
                for physical in (1, scanner.SELECT, 4, 8):
                    with self.subTest(key=key, rotated=rotated, physical=physical):
                        m, stock = Player(image, rotated), Player(native.BASE, rotated)
                        pulses = [(physical, 4), (0, 2)] * 2
                        if physical not in (1, target):
                            pulses += [(physical, 168), (0, 1)]
                        for mask, count in pulses:
                            self.assertEqual(m.scan(mask, count), stock.scan(mask, count))
                        self.assertFalse(m.read32(scanner.PENDING) or m.events)

    def test_invalid_assignment_or_changed_code_rejected_before_writes(self):
        image = firmware.Image(bytes(native.BASE.d))
        changes = []
        for key, enabled in ((None, True), (1, False), (True, True), (0x41, True),
                             (12, True), (4, 'no'), (8, 0), (64, None)):
            with self.assertRaises(ValueError):
                scanner.install(image, changes, key, enabled)
        self.assertEqual(image.d, native.BASE.d)
        for address in (scanner.SCAN, scanner.SCAN+24, scanner.ROUTE, scanner.ARMED):
            off = image.region(0, address)[0]
            image.d[off] ^= 1
            with self.assertRaises(ValueError):
                scanner.install(image, changes, 4, True)
            image.d[off] ^= 1
            self.assertEqual(image.d, native.BASE.d)
        self.assertEqual(changes, [])


if __name__ == '__main__':
    unittest.main()
