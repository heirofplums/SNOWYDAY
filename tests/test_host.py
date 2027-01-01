"""Host-side validation and upload staging tests. Never enumerate or write USB storage."""
import copy
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1] / "src"))
import firmware
import server
import native_engine


class CompilerError(unittest.TestCase):
    def test_illegal_instruction_has_actionable_message(self):
        with patch.object(native_engine.subprocess, 'run') as run:
            for code in (0xc000001d, 0xc000001d - 2**32):
                with self.subTest(code=code):
                    run.return_value.returncode = code
                    with self.assertRaisesRegex(ValueError, 'unsupported CPU instruction'):
                        native_engine.run('--version')


class ProjectValidation(unittest.TestCase):
    def setUp(self):
        self.project=copy.deepcopy(firmware.DEFAULT)

    def test_reject_unknown_features_and_non_boolean_values(self):
        self.project['features']['unmapped']=True
        with self.assertRaises(ValueError):firmware.validate_project(self.project)
        del self.project['features']['unmapped']
        self.project['features']['controls']='true'
        with self.assertRaises(ValueError):firmware.validate_project(self.project)

    def test_animation_presets_survive_save_without_invalidating_a_build(self):
        before=firmware.project_hash(firmware.validate_project(self.project))
        presets={'boot':{'effect':'Fade out','frames':32},'shutdown':{'effect':'Wipe down','frames':9}}
        self.project['animationPresets']=presets
        saved=firmware.validate_project(self.project)
        self.assertEqual(saved['animationPresets'],presets)
        self.assertEqual(firmware.project_hash(saved),before)
        for preset in ({'effect':'Unknown','frames':4},{'effect':'Fade in','frames':1},
                       {'effect':'Fade out','frames':121}):
            self.project['animationPresets']={'shutdown':preset}
            with self.assertRaises(ValueError):firmware.validate_project(self.project)

    def test_animation_fps_round_trip_and_validation(self):
        self.assertNotIn('animationFps',firmware.validate_project(self.project))
        for rates in ({'boot':1}, {'shutdown':60}, {'boot':23.976,'shutdown':12.5}):
            self.project['animationFps']=rates
            self.assertEqual(firmware.validate_project(self.project)['animationFps'],rates)
        for rates in ({'heart':10}, {'boot':0}, {'shutdown':61}, {'boot':True},
                      {'boot':'24'}, {'boot':float('nan')}, [], None):
            self.project['animationFps']=rates
            with self.assertRaisesRegex(ValueError,'FPS'):firmware.validate_project(self.project)

    def test_reject_partial_control_dependencies(self):
        self.project['features']['controls']=False
        with self.assertRaises(ValueError):firmware.validate_project(self.project)

    def test_reject_dimensions_unknown_asset_and_non_pixels(self):
        for assets in ({'1':'1'},{'240':'0'},{'01':'0'*4096},{'1':'x'*4096}):
            self.project['assets']=assets
            with self.assertRaises(ValueError):firmware.validate_project(self.project)

    def test_all_original_bitmaps_can_round_trip(self):
        image=firmware.stock_image()
        self.project['assets']={str(a['id']):firmware.pixels(image,a) for a in firmware.asset_table(image)}
        normalized=firmware.validate_project(self.project)
        self.assertEqual(len(normalized['assets']),245)

    def test_main_menu_icon_page_packing_and_bounds(self):
        import struct
        self.project['assets']={str(i):('0'+'1'*319) for i in range(240,245)}
        stock,image,changes,_,_=firmware.compose(self.project)
        image.finalize();firmware.audit(stock,image,changes)
        for row in firmware.asset_table(image)[240:]:
            self.assertEqual(bytes(image.d[row['offset']:row['offset']+40]),b'\x01'+bytes(39))
            self.assertEqual(firmware.pixels(image,row),'0'+'1'*319)
        offsets=[r['offset'] for r in firmware.asset_table(image)[240:]]
        self.assertEqual(image.d[min(offsets)-1],stock.d[min(offsets)-1])
        self.assertEqual(image.d[max(offsets)+40],stock.d[max(offsets)+40])

    def test_boot_intermediate_words_are_visible_and_originals_preserved(self):
        import struct
        stock,image,_,_,_=firmware.compose(self.project)
        row=firmware.asset_table(stock)[239]
        values=struct.unpack_from('<4096H',stock.d,row['offset'])
        bits=firmware.pixels(stock,row)
        self.assertGreater(sum(v not in (0,65535) for v in values),200)
        self.assertTrue(all(bits[i]=='0' for i,v in enumerate(values) if v!=65535))
        self.assertEqual(image.d[row['offset']:row['offset']+row['size']],stock.d[row['offset']:row['offset']+row['size']])

    def test_long_boot_and_reversed_shutdown_share_packed_frames(self):
        import random
        import struct
        rng = random.Random(42)
        frames = [format(rng.getrandbits(4096),'04096b') for _ in range(240)]
        self.project['intro'] = {'replace': True, 'frames': frames}
        self.project['shutdownFrames'] = frames[::-1]
        stock, image, changes, _, _ = firmware.compose(self.project)
        image.finalize()
        firmware.audit(stock, image, changes)
        base = next(s['offset'] for s in image.sections if s['name']=='images')
        self.assertEqual(struct.unpack_from('<I',image.d,base+16)[0],720)
        for i in range(240):
            offset = base+32+16*(240+i)
            size, address = struct.unpack_from('<II',image.d,offset+8)
            self.assertEqual(size,512)
            reverse = base+32+16*(719-i)
            self.assertEqual(struct.unpack_from('<I',image.d,reverse+12)[0],address)
        for old, new in zip(firmware.asset_table(stock)[:240],firmware.asset_table(image)[:240]):
            self.assertEqual(firmware.pixels(stock,old),firmware.pixels(image,new))

    def test_long_intro_automatically_streams_and_keeps_shutdown_embedded(self):
        import external_boot
        import struct
        self.project['intro']={'replace':False,'skip':False,
            'frames':[format(i,'04096b') for i in range(512)]}
        self.project['animationFps']={'boot':30}
        self.project['shutdownFrames']=['0'*4096,'1'*4096]
        p=firmware.validate_project(self.project)
        _,image,changes,_,_=firmware.compose(p)
        self.assertTrue(firmware.streams_boot(changes))
        base=next(s['offset'] for s in image.sections if s['name']=='images')
        self.assertEqual(struct.unpack_from('<I',image.d,base+16)[0],242)
        with tempfile.TemporaryDirectory() as tmp:
            animation=Path(tmp)/external_boot.NAME
            meta=external_boot.write_animation(p,animation)
            self.assertEqual(meta['frames'],36+512)
            self.assertEqual(struct.unpack_from('<4sIIBB',animation.read_bytes()),(b'SDB1',548,33,0,0))

    def test_duplicate_frames_still_fit_in_a_single_image(self):
        self.project['intro']={'replace':True,'frames':['01'*2048]*6702}
        _,_,changes,_,_=firmware.compose(self.project)
        self.assertFalse(firmware.streams_boot(changes))

    def test_menu_icons_update_active_submenu_panels_without_changing_frames(self):
        bits=''.join('0' if x==y or x==19-y else '1' for y in range(16) for x in range(20))
        self.project['assets']={str(i):bits for i in range(240,245)}
        stock,image,changes,_,_=firmware.compose(self.project)
        image.finalize();firmware.audit(stock,image,changes)
        rows=firmware.asset_table(image)
        for panels in firmware.MENU_PANELS.values():
            for panel in panels:
                row=rows[panel];width=row['width']
                result=firmware.pixels(image,row);original=firmware.pixels(stock,row)
                for y in range(row['height']):
                    for x in range(width):
                        if 5<=x<25 and 6<=y<22:
                            self.assertEqual(result[y*width+x],'1' if bits[(y-6)*20+x-5]=='0' else '0')
                        elif not (3<=x<27 and 4<=y<23):
                            self.assertEqual(result[y*width+x],original[y*width+x])

    def test_configuration_selections_compile_without_reset(self):
        config={'menus':[{'enabled':True,'features':[True]*n} for n in (2,8,8,6,9)],'bindings':{'menu':{'press':'SELECT','double':'NONE','hold':'BACK'},'playback':{'press':'PLAY / PAUSE','double':'REPEAT MODE','hold':'BACK'}}}
        self.project['configuration']=config
        self.assertEqual(firmware.validate_project(self.project)['configuration']['bindings']['select']['menu'],config['bindings']['menu'])
        config['menus'][0]['enabled']=False
        stock,image,changes,_,_=firmware.compose(self.project)
        image.finalize();firmware.audit(stock,image,changes)
        config['menus'][0]['enabled']=True
        config['bindings']['playback']['press']='NONE'
        stock,image,changes,_,_=firmware.compose(self.project)
        image.finalize();firmware.audit(stock,image,changes)

    def test_all_control_environments_validate_and_round_trip(self):
        config={'menus':[{'enabled':True,'features':[True]*n} for n in (2,8,8,6,9)],'bindings':copy.deepcopy(firmware.DEFAULT_BINDINGS)}
        self.project['configuration']=config
        config['menus'][4]['features'][2]=self.project['uacInSettings']
        config['menus'][3]['features'].append(self.project['gaplessPlayback'])
        config['bindings']['knob']['scroll']['clockwise']='NEXT ITEM'
        config['bindings']['rocker']['confirm']['up_press']='NEXT OPTION'
        migrated=firmware.validate_project(self.project)
        self.assertEqual(migrated['configuration']['bindings'],config['bindings'])
        self.assertEqual(migrated['configuration']['menus'][5],dict(enabled=False,features=[]))
        self.assertEqual(migrated['configuration']['menus'][1]['features'],[True]*9+[False])
        self.assertEqual(firmware.validate_project(migrated),migrated)
        stock,image,changes,_,_=firmware.compose(self.project)
        image.finalize();firmware.audit(stock,image,changes)
        config['bindings']['power']={}
        with self.assertRaises(ValueError):firmware.validate_project(self.project)

    def test_stock_mode_preserves_code_with_custom_shutdown_and_label(self):
        for key in ('controls','memory','hideFavorites','volumeDirection'):self.project['features'][key]=False
        self.project['assets']={'1':'0'*4096}
        stock,image,changes,_,_=firmware.compose(self.project)
        image.set_date('20261206');image.finalize()
        firmware.audit(stock,image,changes)
        for module in stock.modules:
            off=stock.l2f(module['code_load']);size=module['code_len']
            self.assertEqual(stock.d[off:off+size],image.d[off:off+size])
        self.assertEqual(firmware.pixels(image,firmware.asset_table(image)[1]),'0'*4096)

    def test_reject_undeclared_instruction_mutation(self):
        stock,image,changes,_,_=firmware.compose(self.project)
        image.d[0x4000]^=1;image.finalize()
        with self.assertRaisesRegex(ValueError,'Undeclared'):firmware.audit(stock,image,changes)


class UploadValidation(unittest.TestCase):
    def test_download_and_usb_reject_swapped_firmware_even_with_valid_crc(self):
        from unittest.mock import Mock

        with tempfile.TemporaryDirectory() as tmp, patch.object(server, 'OUTPUT', Path(tmp)):
            job = 'tested'
            folder = Path(tmp) / job
            folder.mkdir()
            file = folder / server.UPDATE_FILENAME
            stock, image, *_ = firmware.compose(firmware.DEFAULT)
            image.finalize()
            file.write_bytes(image.d)
            manifest = dict(sha256=hashlib.sha256(image.d).hexdigest(),
                            projectHash=firmware.project_hash(firmware.DEFAULT))
            handler = Mock(path=f'/download/{job}/{file.name}')
            handler.trusted.return_value = True
            with patch.dict(server.JOBS, {job: dict(status='ready', manifest=manifest)}):
                server.Handler.do_GET(handler)
                handler.reply.assert_called_once_with(bytes(image.d), content_type='application/octet-stream')
                handler.reply.reset_mock()
                # Restore the stale shuffle flag behavior and repair the checksum.
                offset, _ = stock.region(1, 0x0307ae4e)
                image.patch(1, 0x0307ae4e, stock.d[offset:offset+20])
                image.finalize()
                self.assertEqual(image.crc_calc(), image.crc_stored())
                file.write_bytes(image.d)
                server.Handler.do_GET(handler)
                error, status = handler.reply.call_args.args
                self.assertEqual(status, 400)
                self.assertIn('changed after validation', error['error'])
                with patch.object(server, 'usb_volumes', return_value=[dict(id='test')]), \
                     patch.object(server, 'copy_verified') as transfer:
                    with self.assertRaisesRegex(ValueError, 'changed after validation'):
                        server.upload(job, 'test', True, firmware.DEFAULT)
                    transfer.assert_not_called()

    def test_paired_upload_rejects_a_changed_animation_and_copies_both_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            job='long-intro'
            folder=root/job
            folder.mkdir()
            target=root/'simulated-volume'
            target.mkdir()
            image=bytes(firmware.stock_image().d)
            animation=b'SDB1'+bytes(1020)
            digest=lambda data:hashlib.sha256(data).hexdigest()
            info=dict(sha256=digest(image),projectHash=firmware.project_hash(firmware.DEFAULT),
                      externalBoot=dict(sha256=digest(animation)))
            (folder/'NANOV300.IMG').write_bytes(image)
            (folder/'SNOWBOOT.BIN').write_bytes(animation+b'x')
            volume=dict(id='fixture',drive=str(target),free=100000000)
            with patch.object(server,'OUTPUT',root),patch.dict(server.JOBS,{job:dict(status='ready',manifest=info)}),patch.object(server,'usb_volumes',return_value=[volume]):
                with self.assertRaisesRegex(ValueError,'Animation changed'):
                    server.upload(job,'fixture',True,firmware.DEFAULT)
                self.assertFalse(list(target.iterdir()))
                (folder/'SNOWBOOT.BIN').write_bytes(animation)
                server.upload(job,'fixture',True,firmware.DEFAULT)
            self.assertEqual((target/'SNOWBOOT.BIN').read_bytes(),animation)
            self.assertEqual((target/'NANOV300.IMG').read_bytes(),image)

    def test_scan_prefers_named_internal_volume_by_capacity(self):
        def disk(drive, size, model, label='', pnp=''):
            return dict(drive=drive, size=str(size*1024**2), free='512', model=model, label=label, pnp=pnp)

        rows=[disk('D:',246,'USB Flash Disk'),disk('E:',8192,'ECHO NANO'),
              disk('F:',245,'FiiO DAC'),disk('H:',246,'USB storage',pnp='USBSTOR#PROD_ECHO_NANO')]
        with patch.object(server.os,'name','nt'), patch.object(server.subprocess,'CREATE_NO_WINDOW',0,create=True), patch.object(server.subprocess,'run') as run:
            run.return_value.returncode=0
            run.return_value.stdout=json.dumps(rows)
            volumes=server.usb_volumes()
            self.assertEqual([(d['drive'],d['nanoInternal']) for d in volumes],
                             [('H:',True),('D:',False),('E:',False),('F:',False)])
            run.return_value.stdout=json.dumps(disk('G:',245,'USB Disk',label='ECHO NANO'))
            self.assertTrue(server.usb_volumes()[0]['nanoInternal'])

    def test_reject_unconfirmed_or_stale_build_before_device_access(self):
        with patch.object(server,'usb_volumes',side_effect=AssertionError('Must not enumerate devices')):
            with self.assertRaises(ValueError):server.upload('missing','volume',False,firmware.DEFAULT)
            with self.assertRaises(ValueError):server.upload('missing','volume',True,firmware.DEFAULT)

    def test_reject_disconnected_device(self):
        with patch.dict(server.JOBS,{'unit':{'status':'ready','manifest':{'projectHash':firmware.project_hash(firmware.DEFAULT)}}}):
            with patch.object(server,'usb_volumes',return_value=[]):
                with self.assertRaisesRegex(ValueError,'disconnected'):server.upload('unit','missing',True,firmware.DEFAULT)

    def test_copy_readback_and_backup_in_temporary_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);target=root/'device';backup=root/'backup';target.mkdir();backup.mkdir()
            (target/'NANOV300.IMG').write_bytes(b'previous')
            blob=b'validated new image';digest=hashlib.sha256(blob).hexdigest()
            server.copy_verified(blob,target,backup,digest,'test')
            self.assertEqual((target/'NANOV300.IMG').read_bytes(),blob)
            self.assertEqual(next(backup.glob('*.IMG')).read_bytes(),b'previous')
            self.assertEqual(list(target.glob('*.tmp')),[])

    def test_failed_readback_preserves_existing_image(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'NANOV300.IMG').write_bytes(b'previous')
            with self.assertRaisesRegex(ValueError,'readback'):
                server.copy_verified(b'corrupt',root,root,'invalid hash','test')
            self.assertEqual((root/'NANOV300.IMG').read_bytes(),b'previous')
            self.assertEqual(list(root.glob('*.tmp')),[])

    def test_staging_collision_never_removes_preexisting_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);existing=root/'.snowyday-test.tmp';existing.write_bytes(b'keep')
            with self.assertRaises(FileExistsError):
                server.copy_verified(b'new',root,root,hashlib.sha256(b'new').hexdigest(),'test')
            self.assertEqual(existing.read_bytes(),b'keep')


if __name__=='__main__':unittest.main(verbosity=2)
