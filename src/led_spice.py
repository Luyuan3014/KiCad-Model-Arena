"""Run the fixed-drop LED corners in a private ngspice process."""
import ctypes as ct
import json
import os
from pathlib import Path
import sys


def simulate(dll, ohms):
    if not 1 <= ohms <= 1e6:
        raise ValueError('Invalid resistance')
    output = []

    @ct.CFUNCTYPE(ct.c_int, ct.c_char_p, ct.c_int, ct.c_void_p)
    def capture(msg, index, context):
        output.append(msg.decode('ascii', 'replace'))
        return 0

    @ct.CFUNCTYPE(ct.c_int, ct.c_int, ct.c_bool, ct.c_bool, ct.c_int, ct.c_void_p)
    def on_exit(*args):
        os._exit(1)

    with os.add_dll_directory(str(dll.parent)):
        spice = ct.CDLL(str(dll))
    if spice.ngSpice_Init(capture, None, on_exit, None, None, None, None):
        raise RuntimeError('ngspice initialization failed')
    # Only a validated numeric resistance enters the circuit, never contestant directives.
    lines = [b'LED DC corners', b'Va a 0 4.75', f'Ra a ka {ohms*1.01}'.encode(), b'Vfa ka 0 2.2',
             b'Vb b 0 5.25', f'Rb b kb {ohms*.99}'.encode(), b'Vfb kb 0 1.8', b'.end', None]
    if spice.ngSpice_Circ((ct.c_char_p * len(lines))(*lines)) or spice.ngSpice_Command(b'op'):
        raise RuntimeError('Operating point failed')
    currents = []
    for name in ('va', 'vb'):
        output.clear()
        if spice.ngSpice_Command(f'print -i({name})'.encode()):
            raise RuntimeError('No branch current')
        value = next(line.split('=')[-1] for line in output if f'-i({name}) =' in line)
        currents.append(float(value) * 1000)
    return currents


if __name__ == '__main__':
    print(json.dumps(simulate(Path(sys.argv[1]).resolve(), float(sys.argv[2])), allow_nan=False))
