"""Local stand-in for the atopile components API (components.atopileapi.com),
which is unreachable as of July 2026 (DNS for *.atopileapi.com is gone).

Serves parametric part queries (resistors / capacitors / inductors) from a
catalog of real JLC-stocked jellybean parts harvested from the vendored
atopile packages monorepo, and seeds atopile's EasyEDA CAD cache (via curl,
which passes EasyEDA's TLS fingerprinting where python httpx does not) for
every candidate it returns so `ato build` can attach footprints offline.

Usage:
    python elec/tools/parts_server.py [--port 8747]

ato.yaml points services.components.url at http://127.0.0.1:8747.

Run with any Python >= 3.10; stdlib only.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
VENDOR = PROJECT.parent / "atopile-packages" / "packages"
LOCAL_PARTS = PROJECT / "elec" / "src" / "parts"
EASYEDA_CACHE = PROJECT / "build" / "cache" / "parts" / "easyeda"
EASYEDA_API = "https://easyeda.com/api/products/{lcsc}/components?version=6.4.19.5"
QUERY_LOG = PROJECT / "build" / "parts_server_queries.jsonl"

MAX_CANDIDATES = 3

# Chip package electrical limits: size -> (resistor watts, resistor volts)
R_LIMITS = {"0201": (0.05, 25), "0402": (0.0625, 50), "0603": (0.1, 75),
            "0805": (0.125, 150), "1206": (0.25, 200)}

TOL = {"F": 0.01, "J": 0.05, "K": 0.10, "M": 0.20}


@dataclass
class Part:
    lcsc: int
    mfr: str
    pn: str
    kind: str                     # resistor | capacitor | inductor
    size_key: str                 # BackendPackage-style key, e.g. "R0402", "SMD4x4mm"
    package: str                  # display, e.g. "0402"
    value: float                  # SI: ohm / farad / henry
    tol: float                    # relative, e.g. 0.01
    extras: dict = field(default_factory=dict)  # extra singleton attrs in SI
    description: str = ""

    @property
    def endpoint(self) -> str:
        return {"resistor": "resistors", "capacitor": "capacitors",
                "inductor": "inductors"}[self.kind]


# --------------------------------------------------------------------------
# Part number decoders
# --------------------------------------------------------------------------

def _code3(digits: str) -> float:
    """3-digit E-series code: 2 significant digits x 10^third."""
    return float(digits[:2]) * (10 ** int(digits[2]))


def _code4(digits: str) -> float:
    """4-digit code: 3 significant digits x 10^fourth."""
    return float(digits[:3]) * (10 ** int(digits[3]))


def _rkm(code: str) -> float | None:
    """Yageo-style R/K/M decimal point code: 4K99 -> 4990, 330R -> 330."""
    m = re.fullmatch(r"(\d*)([RKM])(\d*)", code)
    if not m:
        return None
    whole, letter, frac = m.groups()
    mult = {"R": 1.0, "K": 1e3, "M": 1e6}[letter]
    num = float(f"{whole or 0}.{frac or 0}")
    return num * mult


def decode_resistor(mfr: str, pn: str) -> tuple[str, float, float] | None:
    """Return (size, ohms, tol) or None."""
    # UNI-ROYAL 0402WGF1002TCE / 0603WAF... / 0805W8F... / 1206W4F...
    m = re.match(r"^(0402|0603|0805|1206)W.{1,2}F(\d{3})(\d|J)T", pn)
    if m:
        size, digits, suffix = m.groups()
        if digits == "000":
            return None  # 0R jumper, not useful for parametric picks
        ohms = float(digits) / 10 if suffix == "J" else _code4(digits + suffix)
        return size, ohms, 0.01
    # YAGEO RC0402FR-0710KL / RT0402BRD0710KL
    m = re.match(r"^R[CT](0402|0603|0805|1206)\w?R?[FBD]?R?[-]?D?0?7?(.+?)L$", pn)
    if m and pn.startswith(("RC", "RT")):
        size = m.group(1)
        code = m.group(2)
        code = re.sub(r"^-?07", "", code)
        ohms = _rkm(code)
        if ohms:
            return size, ohms, 0.01
    # PANASONIC ERJ2RKF1002X (ERJ2 = 0402)
    m = re.match(r"^ERJ2RKF(\d{4})X$", pn)
    if m:
        return "0402", _code4(m.group(1)), 0.01
    # KOA RK73H1ETTP1821F (1E = 0402)
    m = re.match(r"^RK73H1ETTP(\d{4})F$", pn)
    if m:
        return "0402", _code4(m.group(1)), 0.01
    # FOJAN FRC0402F7502TS
    m = re.match(r"^FRC(0402|0603|0805|1206)([FJ])(\d{4})TS?$", pn)
    if m:
        size, tol_c, digits = m.groups()
        return size, _code4(digits), TOL[tol_c]
    return None


# Samsung voltage letters
SAMSUNG_V = {"R": 4.0, "Q": 6.3, "P": 10.0, "O": 16.0, "A": 25.0, "B": 50.0}
# Yageo CC voltage digits
YAGEO_V = {"5": 6.3, "6": 10.0, "7": 16.0, "8": 25.0, "9": 50.0}
# FH/CCTC/HRE 3-digit voltage codes
V3 = {"100": 10.0, "160": 16.0, "250": 25.0, "350": 35.0, "500": 50.0, "101": 100.0}
CAP_SIZE = {"05": "0402", "10": "0603", "21": "0805", "31": "1206"}


def decode_capacitor(mfr: str, pn: str) -> tuple[str, float, float, float] | None:
    """Return (size, farads, tol, max_volts) or None."""
    # Samsung CL05A105KA5NQNC
    m = re.match(r"^CL(05|10|21|31)[ABCXF](\d{3})([JKMZ])([RQPOAB])", pn)
    if m:
        sz, digits, tol_c, v_c = m.groups()
        return (CAP_SIZE[sz], _code3(digits) * 1e-12,
                TOL.get(tol_c, 0.2), SAMSUNG_V[v_c])
    # YAGEO CC0402KRX7R9BB103 / CC0402JRNPO9BN101
    m = re.match(r"^CC(0402|0603|0805)([JKM])R(?:NPO|X7R|X5R|X7S)([5-9])B[BN]?(\d{3})$", pn)
    if m:
        size, tol_c, v_c, digits = m.groups()
        return size, _code3(digits) * 1e-12, TOL[tol_c], YAGEO_V[v_c]
    # FH 0402B471K500NT / 0603CG101J500NT
    m = re.match(r"^(0402|0603|0805|1206)(?:B|CG)(\d{3})([JKM])(\d{3})NT$", pn)
    if m:
        size, digits, tol_c, v3 = m.groups()
        if v3 not in V3:
            return None
        return size, _code3(digits) * 1e-12, TOL[tol_c], V3[v3]
    # HRE CGA0402X7R562K500GT / CGA0805X5R226M350MT
    m = re.match(r"^CGA(0402|0603|0805)(?:X7R|X5R)(\d{3})([JKM])(\d{3})", pn)
    if m:
        size, digits, tol_c, v3 = m.groups()
        if v3 not in V3:
            return None
        return size, _code3(digits) * 1e-12, TOL[tol_c], V3[v3]
    # CCTC TCC0805X7R684K500DT
    m = re.match(r"^TCC(0402|0603|0805)(?:X7R|C0G|X5R)(\d{3})([JKM])(\d{3})", pn)
    if m:
        size, digits, tol_c, v3 = m.groups()
        if v3 not in V3:
            return None
        return size, _code3(digits) * 1e-12, TOL[tol_c], V3[v3]
    return None


# Hand-curated parts the decoders can't reach (Murata caps, inductors, gap fills)
CURATED: list[Part] = [
    # 634k 0402 1% for the BQ25185 ISET (charge current ~473mA)
    Part(270588, "UNI-ROYAL", "0402WGF6343TCE", "resistor", "R0402", "0402",
         634e3, 0.01, description="634kOhm 0402 1%"),
    # 11.3k 0402 1%: 5V feedback divider bottom leg (pairs with 102k top)
    Part(25851, "UNI-ROYAL", "0402WGF1132TCE", "resistor", "R0402", "0402",
         11.3e3, 0.01, description="11.3kOhm 0402 1%"),
    # 220R 0402 1%: servo PWM series resistors
    Part(25091, "UNI-ROYAL", "0402WGF2200TCE", "resistor", "R0402", "0402",
         220.0, 0.01, description="220Ohm 0402 1%"),
    # 33R 0402 1%: amp I2S source terminations
    Part(25105, "UNI-ROYAL", "0402WGF330JTCE", "resistor", "R0402", "0402",
         33.0, 0.01, description="33Ohm 0402 1%"),
    # Murata caps
    Part(71687, "Murata", "GRM155R71A104KA01D", "capacitor", "C0402", "0402",
         100e-9, 0.10, {"max_voltage": 10.0}, "100nF 10V X7R 0402"),
    Part(76991, "Murata", "GRM155R60J106ME44D", "capacitor", "C0402", "0402",
         10e-6, 0.20, {"max_voltage": 6.3}, "10uF 6.3V X5R 0402"),
    Part(440198, "Murata", "GRM21BR61H106KE43L", "capacitor", "C0805", "0805",
         10e-6, 0.10, {"max_voltage": 50.0}, "10uF 50V X5R 0805"),
    Part(237493, "Murata", "GRM21BZ71E106KE15L", "capacitor", "C0805", "0805",
         10e-6, 0.10, {"max_voltage": 25.0}, "10uF 25V X7R 0805"),
    Part(907991, "Murata", "GRM21BZ71A226ME15L", "capacitor", "C0805", "0805",
         22e-6, 0.20, {"max_voltage": 10.0}, "22uF 10V X7R 0805"),
    Part(162100, "Murata", "GRM1555C1H391FA01D", "capacitor", "C0402", "0402",
         390e-12, 0.01, {"max_voltage": 50.0}, "390pF 50V C0G 0402"),
    # Inductors (for the two TPS63020s: 0.8-1.8uH, SMD4x4mm)
    Part(602028, "cjiang", "FHD4020S-1R0MT", "inductor", "SMD,4x4mm", "4x4mm",
         1.0e-6, 0.20,
         {"max_current": 3.5, "saturation_current": 4.0, "dc_resistance": 0.024},
         "1.0uH 4x4x2mm power inductor"),
    Part(408335, "Sunlord", "MWSA0402S-2R2MT", "inductor", "SMD,4x4mm", "4x4mm",
         2.2e-6, 0.20,
         {"max_current": 3.6, "saturation_current": 4.2, "dc_resistance": 0.039},
         "2.2uH 4x4x2mm power inductor"),
]


# --------------------------------------------------------------------------
# Catalog build
# --------------------------------------------------------------------------

def harvest() -> list[Part]:
    parts: dict[int, Part] = {}
    ato_files: list[Path] = []
    for root in (VENDOR, LOCAL_PARTS):
        if root.is_dir():
            ato_files.extend(root.glob("**/parts/*/*.ato"))
            ato_files.extend(root.glob("*/*.ato"))
    for f in ato_files:
        try:
            text = f.read_text(encoding="utf-8")
        except OSError:
            continue
        m_id = re.search(r'supplier_partno="C(\d+)"', text)
        m_pn = re.search(r'partnumber="([^"]+)"', text)
        m_mfr = re.search(r'manufacturer="([^"]+)"', text)
        if not (m_id and m_pn):
            continue
        lcsc = int(m_id.group(1))
        pn = m_pn.group(1)
        mfr = m_mfr.group(1) if m_mfr else ""

        r = decode_resistor(mfr, pn)
        if r:
            size, ohms, tol = r
            watts, volts = R_LIMITS[size]
            parts[lcsc] = Part(lcsc, mfr, pn, "resistor", f"R{size}", size,
                               ohms, tol,
                               {"max_power": watts, "max_voltage": volts},
                               f"{pn} chip resistor")
            continue
        c = decode_capacitor(mfr, pn)
        if c:
            size, farads, tol, volts = c
            parts[lcsc] = Part(lcsc, mfr, pn, "capacitor", f"C{size}", size,
                               farads, tol, {"max_voltage": volts},
                               f"{pn} MLCC")
    for p in CURATED:
        parts[p.lcsc] = p
    return list(parts.values())


# --------------------------------------------------------------------------
# Literal (de)serialization helpers — see faebryk.library.Literals
# --------------------------------------------------------------------------

def qty_literal(lo: float, hi: float, unit: str) -> dict:
    kind = "Quantity_Set_Discrete" if lo == hi else "Quantity_Interval_Disjoint"
    return {
        "type": kind,
        "data": {
            "intervals": {
                "type": "Numeric_Interval_Disjoint",
                "data": {"intervals": [
                    {"type": "Numeric_Interval", "data": {"min": lo, "max": hi}}
                ]},
            },
            "unit": unit,
        },
    }


def parse_qty_literal(lit: dict | None) -> list[tuple[float, float]] | None:
    """Query literal -> list of (min, max) in SI base units, or None."""
    if not lit or lit.get("type") not in (
            "Quantity_Interval_Disjoint", "Quantity_Set_Discrete"):
        return None
    out = []
    for iv in lit["data"]["intervals"]["data"]["intervals"]:
        lo = iv["data"].get("min")
        hi = iv["data"].get("max")
        out.append((float("-inf") if lo is None else float(lo),
                    float("inf") if hi is None else float(hi)))
    return out or None


def parse_package_names(lit: dict | None) -> set[str] | None:
    if not lit or lit.get("type") != "EnumSet":
        return None
    return {e["name"] for e in lit["data"].get("elements", [])}


UNITS = {"resistance": "ohm", "max_power": "watt", "max_voltage": "volt",
         "capacitance": "farad", "inductance": "henry", "max_current": "ampere",
         "saturation_current": "ampere", "dc_resistance": "ohm",
         "self_resonant_frequency": "hertz"}


def part_attributes(p: Part) -> dict:
    main = {"resistor": "resistance", "capacitor": "capacitance",
            "inductor": "inductance"}[p.kind]
    attrs = {main: qty_literal(p.value * (1 - p.tol), p.value * (1 + p.tol),
                               UNITS[main])}
    for k, v in p.extras.items():
        attrs[k] = qty_literal(v, v, UNITS[k])
    return attrs


def part_component(p: Part) -> dict:
    return {
        "lcsc": p.lcsc,
        "manufacturer_name": p.mfr,
        "part_number": p.pn,
        "package": p.package,
        "datasheet_url": "",
        "description": p.description or p.pn,
        "is_basic": 1,
        "is_preferred": 1,
        "stock": 100000,
        "price": [{"qFrom": 1, "qTo": None, "price": 0.002}],
        "attributes": part_attributes(p),
    }


# --------------------------------------------------------------------------
# EasyEDA cache seeding
# --------------------------------------------------------------------------

def seed_easyeda_cache(lcsc: int) -> bool:
    """Ensure build/cache/parts/easyeda/C<id>/C<id>.json exists and is fresh."""
    cid = f"C{lcsc}"
    dest = EASYEDA_CACHE / cid / f"{cid}.json"
    if dest.exists():
        try:
            data = json.loads(dest.read_text(encoding="utf-8"))
            data["atopile_queried_at"] = time.time()
            dest.write_text(json.dumps(data), encoding="utf-8")
            return True
        except (json.JSONDecodeError, OSError):
            pass  # refetch below
    for attempt in range(4):
        if attempt:
            time.sleep(2 ** attempt)  # EasyEDA rate-limits bursts
        try:
            raw = subprocess.run(
                ["curl", "-s", "--max-time", "30", EASYEDA_API.format(lcsc=cid)],
                capture_output=True, text=True, check=True).stdout
            payload = json.loads(raw)
        except (subprocess.CalledProcessError, json.JSONDecodeError, OSError) as e:
            print(f"[seed] {cid} attempt {attempt + 1} failed: {e}", file=sys.stderr)
            continue
        if not payload.get("success") or not payload.get("result"):
            print(f"[seed] {cid} attempt {attempt + 1}: no data", file=sys.stderr)
            continue
        result = payload["result"]
        result["atopile_queried_at"] = time.time()
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(json.dumps(result), encoding="utf-8")
        print(f"[seed] fetched {cid}", file=sys.stderr)
        return True
    print(f"[seed] {cid} gave up", file=sys.stderr)
    return False


# --------------------------------------------------------------------------
# Query handling
# --------------------------------------------------------------------------

CATALOG: list[Part] = []


def handle_single_query(q: dict) -> list[dict]:
    # Explicit LCSC pick
    if "lcsc" in q:
        lcsc = int(q["lcsc"])
        if not seed_easyeda_cache(lcsc):
            return []
        cid = f"C{lcsc}"
        cached = json.loads(
            (EASYEDA_CACHE / cid / f"{cid}.json").read_text(encoding="utf-8"))
        c_para = cached.get("dataStr", {}).get("head", {}).get("c_para", {})
        return [{
            "lcsc": lcsc,
            "manufacturer_name": c_para.get("Manufacturer", ""),
            "part_number": c_para.get("Manufacturer Part", ""),
            "package": c_para.get("package", ""),
            "datasheet_url": "",
            "description": cached.get("description", ""),
            "is_basic": 0, "is_preferred": 0, "stock": 1000,
            "price": [{"qFrom": 1, "qTo": None, "price": 0.1}],
            "attributes": {},
        }]

    endpoint = q.get("endpoint")
    if endpoint not in ("resistors", "capacitors", "inductors"):
        print(f"[query] unsupported endpoint: {endpoint}", file=sys.stderr)
        return []

    packages = parse_package_names(q.get("package"))
    constraints = {}
    for name in UNITS:
        if name in q:
            ivs = parse_qty_literal(q.get(name))
            if ivs:
                constraints[name] = ivs

    def fits(p: Part) -> bool:
        if p.endpoint != endpoint:
            return False
        if packages is not None and p.size_key not in packages:
            return False
        attrs = {**p.extras}
        main = {"resistors": "resistance", "capacitors": "capacitance",
                "inductors": "inductance"}[endpoint]
        EPS = 1e-6  # float slack so equal-bound intervals (e.g. same ±1%) pass
        for name, ivs in constraints.items():
            if name == main:
                lo, hi = p.value * (1 - p.tol), p.value * (1 + p.tol)
                if not any(lo >= qlo - abs(qlo) * EPS and hi <= qhi + abs(qhi) * EPS
                           for qlo, qhi in ivs):
                    return False
            elif name in attrs:
                v = attrs[name]
                if not any(qlo - abs(qlo) * EPS <= v <= qhi + abs(qhi) * EPS
                           for qlo, qhi in ivs):
                    return False
            # unconstrained-on-part attributes pass
        return True

    candidates = [p for p in CATALOG if fits(p)]

    # Prefer parts whose value sits near the middle of the requested window
    main = {"resistors": "resistance", "capacitors": "capacitance",
            "inductors": "inductance"}[endpoint]
    if main in constraints:
        lo = min(a for a, _ in constraints[main])
        hi = max(b for _, b in constraints[main])
        center = (lo + hi) / 2
        if center > 0 and center != float("inf"):
            candidates.sort(key=lambda p: abs(p.value - center))

    out = []
    for p in candidates[:MAX_CANDIDATES]:
        if seed_easyeda_cache(p.lcsc):
            out.append(part_component(p))
    return out


class Handler(BaseHTTPRequestHandler):
    def _send(self, code: int, body: dict):
        payload = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, fmt, *args):
        print(f"[http] {fmt % args}", file=sys.stderr)

    def do_GET(self):
        m = re.match(r"^/v0/component/lcsc/(\d+)$", self.path)
        if m:
            comps = handle_single_query({"lcsc": int(m.group(1))})
            self._send(200, {"components": comps})
            return
        self._send(404, {"detail": f"unknown path {self.path}"})

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        try:
            data = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            self._send(400, {"detail": "bad json"})
            return

        try:
            QUERY_LOG.parent.mkdir(parents=True, exist_ok=True)
            with QUERY_LOG.open("a", encoding="utf-8") as f:
                f.write(json.dumps({"path": self.path, "body": data}) + "\n")
        except OSError:
            pass

        if self.path == "/v0/query":
            queries = data.get("queries", [])
            results = [{"components": handle_single_query(q)} for q in queries]
            for q, r in zip(queries, results):
                print(f"[query] {q.get('endpoint') or ('C' + str(q.get('lcsc')))} "
                      f"-> {len(r['components'])} candidates", file=sys.stderr)
            self._send(200, {"results": results})
            return

        m = re.match(r"^/v0/query/(\w+)$", self.path)
        if m:
            q = dict(data)
            q.setdefault("endpoint", m.group(1))
            self._send(200, {"components": handle_single_query(q)})
            return

        self._send(404, {"detail": f"unknown path {self.path}"})


def main():
    global CATALOG
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8747)
    args = ap.parse_args()

    CATALOG = harvest()
    by_kind = {}
    for p in CATALOG:
        by_kind[p.kind] = by_kind.get(p.kind, 0) + 1
    print(f"[catalog] {len(CATALOG)} parts: {by_kind}", file=sys.stderr)
    if not (VENDOR.is_dir()):
        print(f"[warn] vendor dir {VENDOR} missing — catalog is curated-only",
              file=sys.stderr)

    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"[serve] http://127.0.0.1:{args.port}", file=sys.stderr)
    server.serve_forever()


if __name__ == "__main__":
    main()
