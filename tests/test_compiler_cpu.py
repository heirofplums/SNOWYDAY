"""Reject machine-specific code in the Windows compiler, including extracted builds."""
from pathlib import Path
import os
import struct
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'firmware/analysis/python-deps'))
from capstone import Cs, CS_ARCH_X86, CS_MODE_64


def machine_code(exe):
    data = exe.read_bytes()
    pe = struct.unpack_from('<I', data, 0x3c)[0]
    if data[pe:pe+6] != b'PE\0\0\x64\x86':
        raise ValueError('Expected a Windows x64 executable')
    table = pe + 24 + struct.unpack_from('<H', data, pe+20)[0]
    for index in range(struct.unpack_from('<H', data, pe+6)[0]):
        section = table + 40*index
        if data[section:section+8].rstrip(b'\0') == b'.text':
            size, rva, raw_size, off = struct.unpack_from('<4I', data, section+8)
            if not size or off+raw_size > len(data):
                raise ValueError('Invalid code section')
            return rva, data[off:off+min(size, raw_size)]
    raise ValueError('Missing code section')


class CompilerCPU(unittest.TestCase):
    def test_baseline_x64(self):
        # The core has no runtime CPU dispatch. Only check our executable,
        # since third-party libraries can dispatch to optimized routines.
        exe = Path(os.environ.get('SNOWYDAY_TEST_CORE', ROOT/'core/snowyday-core.exe'))
        rva, code = machine_code(exe)
        decoder = Cs(CS_ARCH_X86, CS_MODE_64)
        # Leave skipdata off so a failed decode cannot silently skip instructions.
        # TZCNT uses the REP BSF encoding on baseline CPUs for nonzero inputs.
        extensions = set('andn bextr blsi blsmsk blsr bzhi lzcnt mulx pdep pext popcnt rorx sarx shlx shrx'.split())
        end = rva
        for pos, length, mnemonic, operands in decoder.disasm_lite(code, rva):
            if mnemonic.startswith(('v', 'k')) or mnemonic in extensions:
                self.fail(f'{exe.name} at {pos:#x} needs a CPU extension: {mnemonic} {operands}')
            end = pos + length
        self.assertEqual(end, rva+len(code), 'Incomplete compiler disassembly')


if __name__ == '__main__':
    unittest.main()
