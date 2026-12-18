"""V3 USB storage, DAC and charger regression checks."""
from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import firmware
import library_v3 as library
import native_v3 as native
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_PC, UC_ARM_REG_SP


class UsbRefresh(unittest.TestCase):
    def test_session_and_scan_on_both_selected_drives(self):
        for source in ('tf', 'flash'):
            with self.subTest(source=source):
                project = firmware.validate_project(dict(firmware.DEFAULT, autoRefresh=True,
                                                        refreshSource=source))
                _, image, *_ = firmware.compose(project)
                library.verify_usb_refresh(image, native, project)

    def test_disabled_keeps_original_usb_policy(self):
        stock, image, changes, *_ = firmware.compose(dict(firmware.DEFAULT, autoRefresh=False))
        self.assertFalse(any(c['kind'].startswith('auto_refresh') for c in changes))
        module = stock.modules[12]
        start = stock.l2f(module['code_load'])
        end = start + module['code_len']
        self.assertEqual(image.d[start:end], stock.d[start:end])

    def test_usb_controller_resets_session_and_dispatches_only_active_class(self):
        _, image, *_ = firmware.compose(dict(firmware.DEFAULT, autoRefresh=True, uacInSettings=True))
        for mode in ('data', 'dac', 'charge'):
            with self.subTest(mode=mode):
                m = native.Machine(10, 0, image)
                cpu = m.cpu
                config, state = 0x0300c190, 0x0300e730
                # Enter with stale data from a previous session.
                m.write32(state+4, 1)
                cpu.mem_write(config+0x247, bytes([int(mode == 'dac')]))
                cpu.reg_write(UC_ARM_REG_SP, native.RETURN)
                cpu.reg_write(UC_ARM_REG_R0, config)
                cpu.hook_add(UC_HOOK_CODE, lambda *_: m.ret(), begin=0x0306aa42, end=0x0306aa42)
                cpu.emu_start(0x0307a7bf, 0x0307a7e8, count=64)
                self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), 0x0307a7e8)
                self.assertEqual(m.read32(state+4), 0)
                self.assertEqual(m.read32(state), 4 if mode == 'dac' else 1)
                if mode == 'charge':
                    # No USB class active for a charger.
                    m.write32(state, 0)
                calls = []
                def record(uc, addr, size, user):
                    calls.append(addr)
                    m.ret()
                for addr in (library.USB_CLOSE, 0x0307bdec):
                    cpu.hook_add(UC_HOOK_CODE, record, begin=addr, end=addr)
                cpu.emu_start(0x0307a95d, 0x0307a972, count=64)
                self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), 0x0307a972)
                self.assertEqual(calls, {'data':[library.USB_CLOSE], 'dac':[0x0307bdec], 'charge':[]}[mode])
                self.assertEqual(cpu.mem_read(config+0x42, 2), bytes(2))

    def test_control_responses_including_reused_diagnostics(self):
        _, image, *_ = firmware.compose(dict(firmware.DEFAULT, autoRefresh=True))
        m = native.Machine(10, 0, image)
        m.load(12)
        cpu = m.cpu
        packet, device, state = 0x03031000, 0x03031010, 0x03031100
        m.write32(device+0x2c, state)
        m.write32(state+0x7c, state+0x80)
        responses = []
        def control(uc, addr, size, user):
            if addr == 0x0307aa4e:
                self.assertEqual(uc.reg_read(UC_ARM_REG_R0), 1)
                responses.append(uc.mem_read(uc.reg_read(UC_ARM_REG_R1), 1)[0])
            m.ret()
        for addr in (0x0307a9dc, 0x0307ad90, 0x0307aa4e):
            cpu.hook_add(UC_HOOK_CODE, control, begin=addr, end=addr)
        for request, value in ((8, 0), (9, 1), (8, 0), (11, 1), (10, 0), (9, 0), (8, 0)):
            read = request in (8, 10)
            cpu.mem_write(packet, struct.pack('<BBHHH', 0x80 if read else 0, request, value, 0, int(read)))
            cpu.reg_write(UC_ARM_REG_R1, device)
            self.assertEqual(m.call(0x0307cd52, packet), 0)
        self.assertEqual(responses, [0, 1, 1, 0])
        self.assertEqual(cpu.mem_read(0x0300c190+0x42, 2), bytes(2))

    def test_reject_unexpected_storage_layout_before_writing(self):
        image = firmware.stock_image()
        image.d[image.region(12, library.USB_DRIVE)[0]] ^= 1
        changes = []
        with self.assertRaisesRegex(ValueError, 'Unexpected V3 USB storage layout'):
            library.install_usb_refresh(image, changes, 'tf')
        self.assertEqual(changes, [])
