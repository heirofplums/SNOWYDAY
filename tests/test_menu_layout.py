"""Run the V3 list renderers with real image data, labels and player fonts."""
from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import firmware
import menu_layout
import native_v3
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3


# Native paint routine, full paint event, cursor-only event, marquee state.
LISTS = {
    22: (0x0307AFCC, 0x170, 0x171, 0x03006C18),
    23: (0x0307C7F8, 0x173, 0x174, 0x03006524),
    31: (0x0307C900, 0x14F, 0x150, 0x03004E5C),
    32: (0x0307A91C, 0x0CB, 0x0CE, 0x030051C8),
}


def draw_rows(image, module, music=False):
    m = native_v3.Machine(module, 0, image)
    cpu = m.cpu
    sections = {section['name']: section['offset'] for section in image.sections}
    for ptr, key in ((0x0300C474, 'font_a'), (0x0300C478, 'font_b'), (0x0300C490, 'images')):
        m.write32(ptr, sections[key])
    cpu.mem_write(0x0300C6F4, struct.pack('<HH', 128, 32))
    rects, icons = [], []

    def observe(cpu, address, size, data):
        a, b, c, d = (cpu.reg_read(r) for r in
                      (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3))
        if address == 0x0305652C:  # Read assets and glyphs out of the candidate.
            cpu.mem_write(b, bytes(image.d[a:a+c]))
        elif address == 0x03052BC0:
            rects.append(struct.unpack('<4H', cpu.mem_read(a, 8)))
            return  # Execute the native text renderer.
        elif address in (menu_layout.BITMAP, menu_layout.USB_BITMAP, 0x030697A8):
            icons.append((a, b, c))
            if address == menu_layout.BITMAP:
                return  # Execute the native framebuffer blitter.
        elif address == 0x03069256:  # The USB picker writes to the LCD directly.
            rects.append((a, b, a+c, b+d))
        m.ret()

    for addr in (0x0305652C, 0x03052BC0, menu_layout.BITMAP, menu_layout.USB_BITMAP,
                 0x030697A8, 0x03069256, 0x030653F8, 0x0306A736):
        cpu.hook_add(UC_HOOK_CODE, observe, begin=addr, end=addr)

    def half(addr, value):
        cpu.mem_write(addr, struct.pack('<H', value))

    # Two entries with names long enough to activate scrolling in both widths.
    row = 0x03022000
    if module in (23, 31):
        m.write32(row+4, row+0x200)
        for i in range(2):
            text = f'SNOWYDAY ECHO NANO TRACK NUMBER {i+1}\0'
            cpu.mem_write(row+i*0x200+(12 if module == 23 else 112), text.encode('utf-16le'))
    if module == 22:
        m.write32(native_v3.LAST_MENU, 1)
        m.call(0x0307A768, r0=0x03020000)
    elif module == 23:
        half(0x0300EA58, 2)
        half(0x0300EA58+0x1A, 2)
        m.write32(0x0300EA58+0x1C, row)
    elif module == 31:
        m.write32(0x03004E8C, row)
        half(0x03004E8C+8, 2)
        half(0x03004E8C+12, 2)
    elif module == 32:
        m.settings(0xF0 if music else 0x123)
        half(0x03005150, 2)
        half(0x03005150+16, 0xFFFF)
        cpu.mem_write(0x0300421A, bytes([music]))
    if module != 9:
        draw, full, move, marquee = LISTS[module]
        m.write32(marquee+16, 0x03026000)

    for cursor in range(2):
        if module == 22:
            cpu.mem_write(0x0300E898+2, bytes([cursor, 1-cursor]))
        elif module == 23:
            half(0x0300EA58+0x16, cursor)
            half(0x0300EA58+0x18, 1-cursor)
        elif module == 31:
            half(0x03004E8C+0x1EE, cursor)
            half(0x03004E8C+0x1F0, 1-cursor)
        elif module == 32:
            half(0x03005150+4, cursor)
            half(0x03005150+6, 1-cursor)
            half(0x03005150+10, cursor)
        rects.clear()
        icons.clear()
        if module == 9:
            cpu.mem_write(0x0300C05C, bytes([0, 1, cursor, 1, 0]))
            m.call(0x0307DE7C)
        else:
            m.call(0x0306B9A0, move if cursor else full)
            m.call(draw, limit=2_000_000)
        scroll = None if module == 9 else struct.unpack('<4H', cpu.mem_read(marquee+4, 8))
        yield sorted(rects), list(icons), bytes(cpu.mem_read(0x03007790, 640)), scroll


class WideMenuTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.normal = firmware.compose(firmware.DEFAULT)[1]
        cls.wide = firmware.compose(dict(firmware.DEFAULT, wideMenus=True))[1]

    def test_larger_text_window_and_row_repaint(self):
        for module, music, panel in ((22, False, 127), (23, False, 127), (31, False, 148),
                                     (32, False, 130), (32, True, 131), (9, False, 5)):
            with self.subTest(module=module, music=music):
                before = list(draw_rows(self.normal, module, music))
                after = list(draw_rows(self.wide, module, music))
                self.assertIn(panel, [asset for asset, _, _ in before[0][1]])
                for cursor, (rects, icons, frame, scroll) in enumerate(after):
                    self.assertNotIn(panel, [asset for asset, _, _ in icons])
                    self.assertEqual(len(rects), 2)
                    self.assertIn((18, 1, 16*cursor), icons)
                    self.assertIn((18, 31, 16*cursor), icons)
                    for old, new in zip(before[cursor][0], rects):
                        self.assertEqual(old[1:], new[1:])
                        self.assertGreaterEqual(old[0]-new[0], menu_layout.PANEL_WIDTH)
                    if module == 9:
                        continue
                    # Both rows reach across the former strip without touching
                    # the scrollbar. Check that changing selection erases it.
                    for x in range(1, 123):
                        # The first two pixels of each row are clear of text.
                        self.assertEqual(frame[x*5] & 3, 0 if cursor else 3)
                        self.assertEqual(frame[x*5+2] & 3, 3 if cursor else 0)
                    self.assertIn((8, 124, 0), icons)
                    self.assertEqual(frame[124*5:], before[cursor][2][124*5:])
                    if module in (23, 31):
                        self.assertIn((133 if module == 31 else 132, 2, 2+16*cursor), icons)
                        self.assertEqual(scroll, (14, 2+16*cursor, rects[0][2], 14+16*cursor))
                        # Actual native glyphs move left, including text that
                        # was previously clipped from the right-hand edge.
                        def text(buffer, x, width):
                            return bytes(buffer[i*5+j] for i in range(x, x+width) for j in (2, 3))
                        self.assertEqual(text(frame, 14, 64),
                                         text(before[cursor][2], before[cursor][0][0][0], 64))
                        self.assertGreater(len(set(text(frame, 95, 23))), 1)

    def test_legacy_project_and_carousel_unchanged(self):
        legacy = dict(firmware.DEFAULT)
        legacy.pop('wideMenus', None)
        self.assertFalse(firmware.validate_project(legacy)['wideMenus'])
        self.assertEqual(firmware.compose(legacy)[1].d, self.normal.d)
        for region in ('code', 'data'):
            carousel = self.normal.modules[21]
            start = self.normal.l2f(carousel[region+'_load'])
            end = start + carousel[region+'_len']
            self.assertEqual(self.normal.d[start:end], self.wide.d[start:end])
        for row in firmware.asset_table(self.normal):
            start = row['offset']
            end = start+row['size']
            self.assertEqual(self.normal.d[start:end], self.wide.d[start:end])

    def test_unexpected_stock_layout_rejected_before_any_write(self):
        image = firmware.stock_image()
        offset, _ = image.region(9, 0x0307DFB6)
        image.d[offset] ^= 1
        original = bytes(image.d)
        changes = []
        with self.assertRaises(ValueError):
            menu_layout.install(image, changes)
        self.assertEqual(bytes(image.d), original)
        self.assertFalse(changes)


if __name__ == '__main__':
    unittest.main()
