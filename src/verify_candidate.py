"""Run recovered ARM tests against the actual generated image, including optional routes."""
from pathlib import Path
import io
import json
import struct
import sys
import unittest

from firmware import REPO, STOCK, Image, compose, validate_project, audit, pixels, asset_table, DEFAULT_BINDINGS, compiled_assets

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

config=project.get('configuration')
custom=bool(config and project['features']['controls'] and config['bindings']!=DEFAULT_BINDINGS)
menu_changes=bool(config and (config.get('order',list(range(5)))!=list(range(5)) or any(not m['enabled'] or not all(m['features']) for m in config['menus'])))

sys.path[:0] = [str(REPO), str(REPO/'tests')]
sys.argv = ['verify_candidate.py', str(STOCK)]
import build_controls_v8
changes += [dict(kind='date', offset=0, length=4), dict(kind='date_copy', offset=candidate.fw_len, length=4),
            dict(kind='crc', offset=len(candidate.d)-4, length=4)]
build_controls_v8.build = lambda *_: (stock, candidate, changes, calls, preprocess)
import controls_v8_test as native
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_SP


class SelectedOptions(unittest.TestCase):
    def test_menu_memory_enabled_or_original_start_tab(self):
        if project['features']['memory']:
            native.ControlTests('test_main_tab_survives_native_selection_overlay_reload_and_playback').test_main_tab_survives_native_selection_overlay_reload_and_playback()
        else:
            for tab in range(5):
                m = native.Machine(21,0)
                m.write32(native.LAST_MENU, tab)
                m.cpu.reg_write(UC_ARM_REG_SP, 0x03040000)
                m.cpu.emu_start(0x0307a5f5, 0x0307a5fc, count=100)
                self.assertEqual(bytes(m.cpu.mem_read(0x0300e600,2)), b'\x02\0')

    def test_library_count_dispatch_and_wrap_for_selected_visibility(self):
        types = [0,1,3,4,5,10,14,6] if project['features']['hideFavorites'] else [0,1,2,3,4,5,10,14,6]
        m = native.Machine(22,1)
        m.cpu.mem_write(0x03020000,b'\0\0')
        m.call(0x0307a5f4,r0=0x03020000)
        self.assertEqual(bytes(m.cpu.mem_read(0x0300e7a8,1)),bytes([len(types)]))
        dispatched=[]
        def route(cpu,a,s,u):
            dispatched.append(cpu.reg_read(UC_ARM_REG_R0))
            m.ret()
        m.cpu.hook_add(UC_HOOK_CODE, route, begin=0x0307a768, end=0x0307a768)
        for i, kind in enumerate(types):
            self.assertEqual(bytes(m.cpu.mem_read(0x0300e7ad,1)),bytes([i]))
            m.queue(0x40000040); m.call(0x0307b16c)
            self.assertEqual(dispatched[-1],kind)
            m.queue(0x40004000); m.call(0x0307b16c)
        self.assertEqual(bytes(m.cpu.mem_read(0x0300e7ad,1)), b'\0')
        m.queue(0x40008000); m.call(0x0307b16c)
        self.assertEqual(bytes(m.cpu.mem_read(0x0300e7ad,1)),bytes([len(types)-1]))

    def test_volume_direction_and_clamps_for_selected_option(self):
        for rotation in (0,1):
            for counter in (2,3):
                for start in (0,60,120):
                    m = native.Machine(32,10)
                    m.settings(0xed,4)
                    m.cpu.hook_add(UC_HOOK_CODE,lambda *_:m.ret(), begin=0x03071374,end=0x03071374)
                    m.queue(0x40000040);m.call(0x0307b4a4)
                    self.assertEqual(m.read32(0x0300e5b4),0x0307e6ec)
                    m.write32(native.STATE+0x1c,rotation)
                    m.cpu.mem_write(0x0300c06a,bytes([start]))
                    m.cpu.mem_write(native.STATE+counter,b'\1');m.write32(native.STATE+8,1)
                    m.call(0x03059914,r0=0x0300e5b4)
                    delta=-1 if (counter==2)==bool(rotation) else 1
                    if project['features']['volumeDirection']: delta=-delta
                    self.assertEqual(bytes(m.cpu.mem_read(0x0300c06a,1)),bytes([max(0,min(120,start+delta))]))

    def test_branch_entries_and_literals_match_selected_memory_hooks(self):
        from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB, CS_GRP_CALL, CS_GRP_JUMP
        from capstone.arm import ARM_OP_IMM, ARM_OP_MEM, ARM_REG_PC
        inside = lambda address:any(a <= address < a+n for a,n in native.RETIRED_BINS)
        md = Cs(CS_ARCH_ARM, CS_MODE_THUMB);md.detail=True;md.skipdata=True
        entries=set();literals=[];pointers=[]
        for module in candidate.modules:
            if not 0x03000000 <= module['code_exec'] < 0x03100000: continue
            off=candidate.l2f(module['code_load'])
            for ins in md.disasm(bytes(candidate.d[off:off+module['code_len']]),module['code_exec']):
                if not ins.id or (module['index']==0 and (inside(ins.address) or 0x03063ce4<=ins.address<0x03063cf8)):continue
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
        from control_configuration import SLOTS as configured_slots
        slots=configured_slots if custom else native.SLOTS
        memory=slots['memory'][0] if custom else slots['menu_memory'][0]
        expected={(m,a,slots['input'][0]) for m,a in calls}|{
            (0,0x0306393a,slots['guard'][0]),(0,0x03063a7a,slots['raw'][0]),
            (0,0x03063c14,slots['finish'][0])}
        if project['features']['memory']:
            expected.add((21,0x0307a5f8,memory))
        library_changes=bool(config and any(not all(config['menus'][i]['features']) for i in (1,2)))
        if project['features']['memory'] or custom or library_changes:
            expected.add((21,0x0307ad02,memory+8))
        self.assertEqual(entries,expected);self.assertEqual(literals,[]);self.assertEqual(pointers,[])


replaced = {
    'test_main_tab_survives_native_selection_overlay_reload_and_playback',
    'test_library_without_favorites_wraps_and_dispatches_every_remaining_row',
    'test_volume_limit_native_widget_reverses_only_knob_direction_and_clamps',
    'test_incoming_branches_shared_literals_and_arm_function_pointers',
}
loader = unittest.TestLoader()
suite = unittest.TestSuite()
if project['features']['controls']:
    for cls in (native.ControlTests,native.StorageTests,native.ImageAuditTests):
        for name in loader.getTestCaseNames(cls):
            if name in replaced:continue
            if menu_changes and name in {
                'test_knob_control_removed_from_every_language_tree_and_native_selection',
                'test_big_main_menu_side_sequences_match_c205',
                'test_native_main_menu_side_navigation_and_knob_disabled',
            }:continue
            if custom:
                if cls is native.ControlTests and name not in {
                    'test_only_declared_changes_differ_from_c208',
                    'test_top_button_driver_sequences_match_stock',
                    'test_inactive_gesture_timestamp_cannot_affect_native_top_button_counts',
                    'test_empty_library_does_not_post_track_request',
                    'test_headphone_return_relay_and_shared_literals_preserved',
                    'test_combined_rockers_do_nothing',
                }:continue
                if name in {'test_pending_double_click_state_and_storage_share_no_memory',
                            'test_patch_boundaries_and_new_branch_targets'}:continue
            suite.addTest(cls(name))
    if not custom and not menu_changes:
        suite.addTests(loader.loadTestsFromTestCase(SelectedOptions))
    else:
        suite.addTest(SelectedOptions('test_branch_entries_and_literals_match_selected_memory_hooks'))
from verify_configuration import tests
suite.addTests(tests(native,candidate,project))
result = unittest.TextTestRunner(verbosity=2).run(suite)
sys.exit(0 if result.wasSuccessful() else 1)
