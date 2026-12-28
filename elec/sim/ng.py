"""Run ngspice commands through the ngspice.dll that ships with KiCad.

    python ng.py "source fsr.cir"
    python ng.py "source esd.cir"
    python ng.py "source pullup_sweep.cir"

Run it from this directory: the netlists write their data files next to
themselves. Set KICAD_BIN if KiCad is not in the default location.
"""
import ctypes, os, sys

kicad = os.environ.get("KICAD_BIN", r"C:\Program Files\KiCad\10.0\bin")
os.add_dll_directory(kicad)
ng = ctypes.CDLL(os.path.join(kicad, "ngspice.dll"))
out = []
CB = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_void_p)
ST = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_void_p)
EX = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_int, ctypes.c_bool, ctypes.c_bool, ctypes.c_int, ctypes.c_void_p)
BG = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_bool, ctypes.c_int, ctypes.c_void_p)
cb = CB(lambda s, i, p: (out.append(s.decode(errors="replace")), 0)[1])
st = ST(lambda s, i, p: 0); ex = EX(lambda a, b, c, d, e: 0); bg = BG(lambda a, b, c: 0)
ng.ngSpice_Init(cb, st, ex, None, None, bg, None)
for c in sys.argv[1:]:
    ng.ngSpice_Command(c.encode())
print("\n".join(l for l in out if l.startswith("stdout") or "rror" in l))
