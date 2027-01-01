"""Check product identity and, with SNOWYDAY_MAKENSIS set, exercise local fixture links."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = (ROOT / 'build/SNOWYDAY.nsi').read_text(encoding='utf-8')


class InstallerBrand(unittest.TestCase):
    def test_name(self):
        info = json.loads((ROOT / 'electron/package.json').read_text(encoding='utf-8'))
        self.assertEqual(info['productName'], 'SNOWYDAY')
        self.assertEqual(info['version'], json.loads((ROOT / 'package.json').read_text())['version'])
        launcher = (ROOT / 'Launch SNOWYDAY.vbs').read_text(encoding='utf-8')
        self.assertIn(r'portable = root & "\dist\SNOWYDAY.Portable.' + info['version'] + '.exe"',
                      launcher.splitlines())
        self.assertIn('!define STUDIO "SNOWYDAY"', SCRIPT.splitlines())
        self.assertIn('Name "${STUDIO}"', SCRIPT.splitlines())
        self.assertIn('"DisplayName" "${STUDIO}"', SCRIPT)
        self.assertEqual(re.findall(r'^\s*CreateShortCut\s+"([^"]+)"', SCRIPT, re.I | re.M),
                         [r'${DIR}\${STUDIO}.lnk'])
        for directory in ('$DESKTOP', '$SMPROGRAMS'):
            for command in ('InstallLink', 'UninstallLink'):
                self.assertIn(f'!insertmacro {command} "{directory}"', SCRIPT)

    @unittest.skipUnless(os.name == 'nt' and os.getenv('SNOWYDAY_MAKENSIS'), 'requires Windows NSIS')
    def test_upgrade_links_in_isolation(self):
        # Only extract the link macros. Never run the production installer on the test PC.
        macros = SCRIPT[SCRIPT.index('!macro CheckLink'):SCRIPT.index('Section "')]
        for forbidden in ('$DESKTOP', '$SMPROGRAMS', '$LOCALAPPDATA', 'WriteReg', 'RMDir'):
            self.assertNotIn(forbidden, macros)
        with tempfile.TemporaryDirectory(prefix='link test ') as folder:
            base = Path(folder)
            helper = base / 'CloseInstalledStudio.exe'
            subprocess.run([Path(os.environ['WINDIR']) / 'Microsoft.NET/Framework64/v4.0.30319/csc.exe',
                            '/nologo', '/target:winexe', '/out:' + str(helper),
                            ROOT / 'build/CloseInstalledStudio.cs'], check=True)
            for name in ('old', 'current', 'unrelated'):
                shutil.copy2(helper, base / (name + '.exe'))
            header = r'''
Unicode true
!include "LogicLib.nsh"
!define STUDIO "SNOWYDAY"
!define PROFILE "SNOWYDAY 2"
!define CURRENT_EXE "$EXEDIR\current.exe"
!define LEGACY_EXE "$EXEDIR\old.exe"
RequestExecutionLevel user
SilentInstall silent
Name "Shortcut test"
OutFile "test.exe"
'''
            body = r'''
Section
  StrCpy $INSTDIR "$EXEDIR"
  InitPluginsDir
  File /oname=$PLUGINSDIR\CloseInstalledStudio.exe "CloseInstalledStudio.exe"
  CreateDirectory "$EXEDIR\prior"
  CreateDirectory "$EXEDIR\fresh"
  CreateDirectory "$EXEDIR\foreign"
  CreateShortcut "$EXEDIR\prior\SNOWYDAY 2.lnk" "${CURRENT_EXE}"
  CreateShortcut "$EXEDIR\prior\SNOWYDAY.lnk" "${LEGACY_EXE}"
  CreateShortcut "$EXEDIR\foreign\SNOWYDAY.lnk" "$EXEDIR\unrelated.exe"
  !insertmacro InstallLink "$EXEDIR\prior" prior
  !insertmacro InstallLink "$EXEDIR\prior" prior
  !insertmacro InstallLink "$EXEDIR\fresh" fresh
  !insertmacro InstallLink "$EXEDIR\foreign" foreign
  !insertmacro CheckLink "$EXEDIR\prior\SNOWYDAY.lnk" "${CURRENT_EXE}"
  StrCmp $0 0 +2
    Goto failed
  IfFileExists "$EXEDIR\prior\SNOWYDAY 2.lnk" failed
  !insertmacro UninstallLink "$EXEDIR\prior" prior
  !insertmacro UninstallLink "$EXEDIR\foreign" foreign
  SetErrorLevel 0
  Quit
failed:
  SetErrorLevel 3
SectionEnd
'''
            (base / 'test.nsi').write_text(header + macros + body, encoding='utf-8')
            subprocess.run([os.environ['SNOWYDAY_MAKENSIS'], '/V2', 'test.nsi'], cwd=base, check=True)
            subprocess.run([base / 'test.exe'], cwd=base, check=True, timeout=45)
            for directory, target in [('prior', 'old'), ('fresh', 'current'), ('foreign', 'unrelated')]:
                link = base / directory / 'SNOWYDAY.lnk'
                self.assertEqual(list(link.parent.glob('*.lnk')), [link])
                subprocess.run([helper, '--owns', link, base / (target + '.exe')], check=True)


if __name__ == '__main__':
    unittest.main()
