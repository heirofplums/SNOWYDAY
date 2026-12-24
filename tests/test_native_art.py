"""Compare native artwork, display hooks and sidecars to the reference compiler."""
import hashlib
import io
from pathlib import Path
import struct
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
import external_boot
import firmware
import native_engine


def frame(index):
    return f'{index:016b}' * 256


class NativeArtwork(unittest.TestCase):
    def compare(self, expected_frames=0, **changes):
        project = firmware.validate_project(dict(firmware.DEFAULT, **changes))
        date = '20261206'
        _, reference, patches, *_ = firmware.compose(project)
        reference.set_date(date)
        reference.finalize()
        self.assertEqual(firmware.streams_boot(patches), bool(expected_frames))
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            result = native_engine.compile_project(project, directory, date)
            image = (directory / 'candidate.bin').read_bytes()
            self.assertEqual(len(image), len(reference.d))
            if image != reference.d:
                offset = next(i for i, pair in enumerate(zip(image, reference.d))
                              if pair[0] != pair[1])
                self.fail(f'Native image first differs at {offset:#x}')
            self.assertEqual(result['sha256'], hashlib.sha256(image).hexdigest())
            self.assertEqual(result['frames'], expected_frames)
            sidecar = directory / external_boot.NAME
            if not expected_frames:
                self.assertFalse(sidecar.exists())
                self.assertEqual(result['bootSha256'], '')
                return
            expected = directory / 'reference.bin'
            metadata = external_boot.write_animation(project, expected)
            self.assertEqual(result['bootSha256'], metadata['sha256'])
            self.assertEqual(sidecar.stat().st_size, (expected_frames + 1) * 512)
            self.assertEqual(hashlib.sha256(sidecar.read_bytes()).hexdigest(), metadata['sha256'])
            with sidecar.open('rb') as stream:
                return struct.unpack('<4sIIBB', stream.read(14))

    def test_every_bitmap_and_panel_override(self):
        rows = firmware.asset_table(firmware.stock_image())
        assets = {}
        for row in rows:
            count = row['width'] * row['height']
            pattern = f"{row['id'] + 1:016b}"
            assets[str(row['id'])] = (pattern * ((count + 15) // 16))[:count]
        self.compare(assets=assets)
        self.compare(assets={k: assets[k] for k in ('6', '240', '241', '242', '243', '244')},
                     wideMenus=True, shutdownFrames=[])

    def test_cleared_intro_and_still_screensaver(self):
        self.compare(intro={'replace': True}, shutdownFrames=[frame(42)],
                     screensaver=True, screensaverFrames=[frame(13)])

    def test_duplicate_frames_fit_without_losing_timing_or_order(self):
        # The directory must retain every occurrence even when most payloads alias.
        self.compare(intro=dict(frames=[frame(1), frame(2)] * 650, replace=True,
                                skip=True, key='VOLUME', knob=True),
                     animationFps=dict(boot=1, shutdown=59.94, screensaver=23.976),
                     shutdownFrames=[frame(9), frame(5), frame(9)],
                     screensaver=True, screensaverBrightness=5,
                     screensaverFrames=[frame(2), frame(1)], gaplessPlayback=True)

    def test_stream_preserves_stock_prefix_edits_and_skip(self):
        header = self.compare(2036, assets={'204': frame(44), '239': frame(22)},
                              intro=dict(frames=[frame(i) for i in range(2000)], skip=True,
                                         key='VOLUME', knob=True),
                              animationFps={'boot': 29.97})
        self.assertEqual(header, (b'SDB1', 2036, 33, 12, 1))

    def test_stream_replaces_intro_and_leaves_independent_sequences(self):
        header = self.compare(2000, intro=dict(frames=[frame(i) for i in range(2000)],
                                               replace=True, skip=True, key='SELECT'),
                              shutdownFrames=[frame(4), frame(7)], screensaver=True,
                              animationFps=dict(boot=60, shutdown=1, screensaver=20))
        self.assertEqual(header, (b'SDB1', 2000, 17, 64, 0))

    def test_overflow_in_independent_sequences_fails_without_output(self):
        project = firmware.validate_project(dict(
            firmware.DEFAULT, intro=dict(frames=[frame(42)], replace=True),
            screensaver=True, screensaverFrames=[frame(i) for i in range(2000)]))
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            with self.assertRaises(ValueError):
                native_engine.compile_project(project, directory, '20261206')
            self.assertFalse((directory / 'candidate.bin').exists())
            self.assertFalse((directory / external_boot.NAME).exists())

    def test_malformed_art_request_fails_before_writing_outputs(self):
        project = firmware.validate_project(dict(firmware.DEFAULT, assets={'240': '0' * 320}))
        request = io.BytesIO()
        native_engine.write_request(project, request)
        wire = request.getvalue()
        start = wire.index(b'ART1')
        first = start + 28
        cases = {
            'truncated pixels': wire[:-1],
            'nonbinary pixel': wire[:-1] + b'2',
            'trailing frame data': wire + b'1',
            'unknown asset': wire[:first] + struct.pack('<I', 245) + wire[first + 4:],
            'duplicate asset': (wire[:start + 4] + struct.pack('<I', 2)
                                + wire[start + 8:] + wire[first:]),
            'zero period': wire[:start + 20] + bytes(4) + wire[start + 24:],
            'unsupported flags': wire[:start + 24] + struct.pack('<I', 16) + wire[first:],
        }
        for name, data in cases.items():
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp:
                directory = Path(tmp)
                path = directory / 'artwork.sdc'
                path.write_bytes(data)
                with self.assertRaisesRegex(ValueError, 'bitmap|artwork|animation'):
                    native_engine.run('compile', firmware.STOCK.resolve(), path,
                                      '20261206', cwd=directory)
                self.assertFalse((directory / 'candidate.bin').exists())
                self.assertFalse((directory / external_boot.NAME).exists())


if __name__ == '__main__':
    unittest.main()
