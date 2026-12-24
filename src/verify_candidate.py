"""Run recovered ARM tests against the actual generated image, including optional routes."""
from pathlib import Path
import json
import struct
import sys
import unittest

from firmware import Image, compose, validate_project, audit, pixels, asset_table, compiled_assets

candidate_path, project_path = map(Path, sys.argv[1:3])
project = validate_project(json.loads(project_path.read_text(encoding='utf-8')))
stock, expected, changes, calls, preprocess = compose(project)
candidate = Image(candidate_path.read_bytes())
expected.set_date(candidate.date)
expected.finalize()
if candidate.d != expected.d:
    raise ValueError('Candidate differs from the selected project')
audit(stock, candidate, changes)
print('PASS: exact project reconstruction, mutation bounds, CRC, headers, module layout, bitmap bounds')
for key, value in compiled_assets(project,stock).items():
    if pixels(candidate, asset_table(candidate)[int(key)]) != value:
        raise ValueError('Artwork round-trip failed')
print(f"PASS: {len(project['assets'])} edited bitmaps round-trip exactly")

import native_v3 as native
import verify_uac
from verify_configuration import tests
from control_configuration import SLOTS, RETIRED_BINS

print(verify_uac.verify(candidate, project))
if project['wideMenus']:
    import menu_layout
    menu_layout.verify(candidate)
    print('PASS: wide scrolling menus')
if project['autoRefresh']:
    import library_v3
    print(library_v3.verify_usb_refresh(candidate, native, project))
import verify_gapless
print(verify_gapless.verify(candidate, project, native))
from build_variant import DUAL_POWER_TEST, POWER_CONTROLS
if DUAL_POWER_TEST:
    import dual_power_boot, dual_power_v3
    key, defer = 0x40, False
    if POWER_CONTROLS:
        import power_controls
        key, defer = power_controls.mode(project)
    if key is not None:
        print(dual_power_boot.verify(candidate, native, key))
    print(dual_power_v3.verify(candidate, native, key, defer))
elif project['features']['controls'] and project['shutdownControl']['key'] != 'knob':
    import shutdown_scanner
    from firmware import SHUTDOWN_KEYS
    shutdown = project['shutdownControl']
    print(shutdown_scanner.verify(candidate, native, SHUTDOWN_KEYS[shutdown['key']], shutdown['safeguard']))
else:
    # Original keeps the factory scanner. Custom changes only the knob threshold.
    from shutdown_scanner import POLL, END, KNOB_WINDOW, POWER_HOLD
    off = stock.region(0, POLL)[0]
    scanner = bytearray(stock.d[off:off+END-POLL])
    if project['features']['controls']:
        scanner[KNOB_WINDOW-POLL] = POWER_HOLD - 1
    if candidate.d[off:off+END-POLL] != scanner:
        raise ValueError('The shutdown handler does not match the selected layout.')


class SelectedOptions(unittest.TestCase):
    def test_branch_entries_and_literals_match_selected_memory_hooks(self):
        from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB, CS_GRP_CALL, CS_GRP_JUMP
        from capstone.arm import ARM_OP_IMM, ARM_OP_MEM, ARM_REG_PC
        inside = lambda address:any(a <= address < a+n for a,n in RETIRED_BINS)
        md = Cs(CS_ARCH_ARM, CS_MODE_THUMB);md.detail=True;md.skipdata=True
        entries=set();literals=[];pointers=[]
        for module in candidate.modules:
            if not 0x03000000 <= module['code_exec'] < 0x03100000: continue
            off=candidate.l2f(module['code_load'])
            for ins in md.disasm(bytes(candidate.d[off:off+module['code_len']]),module['code_exec']):
                if not ins.id or (module['index']==0 and (inside(ins.address))):continue
                if ins.group(CS_GRP_CALL) or ins.group(CS_GRP_JUMP):
                    if ins.operands and ins.operands[-1].type==ARM_OP_IMM and inside(ins.operands[-1].imm):
                        entries.add((module['index'],ins.address,ins.operands[-1].imm))
                if ins.mnemonic.startswith('ldr') and len(ins.operands)>1 and ins.operands[1].type==ARM_OP_MEM and ins.operands[1].mem.base==ARM_REG_PC:
                    target=((ins.address+4)&~3)+ins.operands[1].mem.disp
                    if inside(target):literals.append(target)
            for kind in ('code','data'):
                if not 0x03000000<=module[kind+'_exec']<0x03100000:continue
                off=stock.l2f(module[kind+'_load']);raw=stock.d[off:off+module[kind+'_len']]
                for j in range(0,len(raw)-3,2):
                    if inside(struct.unpack_from('<I',raw,j)[0]&~1):pointers.append(off+j)
        expected={(m,a,SLOTS['input'][0]) for m,a in calls}|{
            (0,0x03063982,SLOTS['guard'][0]),(0,0x03063a04,SLOTS['guard'][0]),
            (0,0x03063c5c,SLOTS['finish'][0]),(21,0x0307ae76,SLOTS['memory'][0]+8)}
        if project['features']['memory']:
            expected.add((21,0x0307a76c,SLOTS['memory'][0]))
        self.assertEqual(entries,expected)
        self.assertEqual(literals,[])
        self.assertEqual(pointers,[])


from firmware import streams_boot
import verify_music
suite = unittest.TestSuite()
suite.addTests(verify_music.tests(native,candidate,project))
if streams_boot(changes):
    import external_boot
    import verify_external_boot
    suite.addTests(verify_external_boot.tests(candidate, project, candidate_path.parent, native))
    project = external_boot.effective_project(project)
import saver_runtime
print(saver_runtime.verify(candidate,project,native))
if any(change['kind'] == 'softlock_volume' for change in changes):
    import softlock_volume
    print(softlock_volume.verify(candidate, native, saver=project['screensaver']))
suite.addTests(tests(native,candidate,project))
if project['features']['controls']:
    suite.addTests(unittest.defaultTestLoader.loadTestsFromTestCase(SelectedOptions))
result = unittest.TextTestRunner(verbosity=2).run(suite)
sys.exit(0 if result.wasSuccessful() else 1)
