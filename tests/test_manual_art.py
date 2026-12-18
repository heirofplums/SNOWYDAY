"""Verify that every shipped device path comes unchanged from the supplied PDF."""
from pathlib import Path
import json
import unittest
import xml.etree.ElementTree as ET
from importlib.util import find_spec

ROOT=Path(__file__).resolve().parents[1]


class SourceArtwork(unittest.TestCase):
    @unittest.skipUnless((ROOT/'firmware/analysis/echo-nano-manual.pdf').is_file() and find_spec('pdfplumber'),
                         'Provide the ECHO NANO manual and install pdfplumber to compare its original artwork.')
    def test_both_views_preserve_original_path_coordinates_and_line_widths(self):
        import pdfplumber
        regions={'buttons':(32,73,49,172),'screen':(83,73,112,172)}
        with pdfplumber.open(ROOT/'firmware/analysis/echo-nano-manual.pdf') as pdf:
            page=pdf.pages[1]
            for name,(left,top,right,bottom) in regions.items():
                source=[o for items in page.objects.values() for o in items if 'path' in o and o['x0']>=left and o['x1']<=right and o['top']>=top and o['bottom']<=bottom]
                svg=ET.parse(ROOT/f'src/web/device-{name}.svg')
                paths=svg.findall('.//{http://www.w3.org/2000/svg}path')
                self.assertEqual(len(source),len(paths))
                self.assertEqual(len(paths),419 if name=='buttons' else 597)
                for original,shipped in zip(source,paths):
                    commands=[]
                    for command,*points in original['path']:
                        commands.append('Z' if command=='h' else command.upper()+' '+' '.join(str(n) for point in points for n in point))
                    self.assertEqual(shipped.attrib['d'],' '.join(commands))
                    self.assertEqual(float(shipped.attrib['stroke-width']),original['linewidth'])
                group=svg.find('{http://www.w3.org/2000/svg}g')
                expected=f"matrix(0 -1 1 0 {-min(o['top'] for o in source)} {max(o['x1'] for o in source)})"
                self.assertEqual(group.attrib['transform'],expected)

    def test_interface_has_no_3d_device_or_rotation_controls(self):
        for name in ('index.html','style.css','app.js'):
            text=(ROOT/'src/web'/name).read_text(encoding='utf-8')
            for old in ('rotateX(', 'rotateY(', 'preserve-3d', 'perspective:', 'auto-rotate', 'Drag to rotate'):
                self.assertNotIn(old,text)


if __name__=='__main__':unittest.main(verbosity=2)
