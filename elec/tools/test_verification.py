"""Mutation tests for errors that a successful generator can hide."""

import json
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

from bedpresence import check_board, check_drc
from netlist import child, children, compare, parse_sexpr, pcb_data, properties
from footprints import absolute
from verify import (
    REFERENCE,
    ROOT,
    aperture_size,
    assembly_files,
    check_drills,
    check_flashes,
    expected_holes,
)


def gerber(flashes, integer=4, decimals=6, inches=False):
    """An RS-274X layer as another exporter or KiCad version might write it."""
    unit = 25.4 if inches else 1.0
    out = [
        "G04 synthetic*",
        f"%FSLAX{integer}{decimals}Y{integer}{decimals}*%",
        "%MOIN*%" if inches else "%MOMM*%",
    ]
    apertures = {}
    for *_, w, h in flashes:
        apertures.setdefault((w, h), len(apertures) + 10)
    out += [f"%ADD{d}R,{w / unit:.6f}X{h / unit:.6f}*%" for (w, h), d in apertures.items()]
    last = None
    for ref, x, y, w, h in flashes:
        out += [f"%TO.C,{ref}*%", f"D{apertures[w, h]}*"]
        X, Y = (round(v / unit * 10**decimals) for v in (x, y))
        # Modal coordinates: omit an axis that did not change.
        out.append(("" if last and last[0] == X else f"X{X}") + ("" if last and last[1] == Y else f"Y{Y}") + "D03*")
        out.append("%TD*%")
        last = X, Y
    return "\n".join(out + ["M02*", ""])


def pads(tree, layer):
    """(ref, x, y, w, h) of every pad on a front layer, Gerber Y up."""
    found = []
    for fp in children(tree, "footprint"):
        ref = properties(fp)["reference"]
        for pad in children(fp, "pad"):
            layers = child(pad, "layers")[1:]
            if layer in layers or "*." + layer.split(".")[1] in layers:
                w, h = map(float, child(pad, "size")[1:])
                if round(float((child(pad, "at") + [0])[3]) / 90) % 2:
                    w, h = h, w
                x, y = absolute(fp, pad)
                found.append((ref, x, -y, w, h))
    return found


class BoardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = [
            json.loads((ROOT / "catalog" / f"{name}.json").read_text())
            for name in ("parts", "assembly", "footprints")
        ]

    def setUp(self):
        self.tree = parse_sexpr(REFERENCE.read_text())
        self.fps = {
            properties(fp)["reference"]: fp for fp in children(self.tree, "footprint")
        }
        self.ground = [p for p in children(self.fps["U7"], "pad") if p[1] == "41"]

    def verify(self):
        check_board(self.tree, *self.catalog)

    def test_reference(self):
        self.verify()

    def test_partial_ground(self):
        self.ground[0].remove(child(self.ground[0], "net"))
        with self.assertRaisesRegex(ValueError, "U7.41"):
            pcb_data(self.tree)

    def test_duplicate_reference(self):
        self.tree.append(self.fps["C1"])
        with self.assertRaisesRegex(ValueError, "duplicate"):
            pcb_data(self.tree)

    def test_pin_inventory_and_supplier(self):
        comps, nets = pcb_data(self.tree)
        for key, value in [("pad_counts", {"41": 1}), ("lcsc", "")]:
            with self.subTest(key=key), tempfile.TemporaryDirectory() as tmp:
                candidate = Path(tmp) / "test.json"
                changed = dict(comps, U7={**comps["U7"], key: value})
                candidate.write_text(
                    json.dumps(
                        {
                            "components": changed,
                            "nets": {k: list(v) for k, v in nets.items()},
                        }
                    )
                )
                with redirect_stdout(StringIO()):
                    self.assertFalse(compare(str(REFERENCE), str(candidate)))

    def test_singletons(self):
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
            a, b = Path(tmp) / "a.json", Path(tmp) / "b.json"
            a.write_text('{"components":{"U1":{}},"nets":{"NC":[["U1","1"]]}}')
            b.write_text('{"components":{"U1":{}},"nets":{}}')
            self.assertTrue(compare(str(a), str(b)))
            self.assertFalse(compare(str(a), str(b), strict=True))

    def test_wrong_pull_down(self):
        next(p for p in children(self.fps["R2"], "property") if p[1] == "Value")[2] = (
            "10k"
        )
        with self.assertRaisesRegex(ValueError, "R2: expected"):
            self.verify()

    def test_missing_pin(self):
        self.fps["U7"].remove(self.ground.pop())
        with self.assertRaisesRegex(ValueError, "U7: missing"):
            self.verify()

    def test_mask(self):
        child(self.ground[0], "layers").remove("F.Mask")
        with self.assertRaisesRegex(ValueError, "U7: missing"):
            self.verify()

    def test_drill(self):
        child(child(self.fps["P1"], "pad"), "drill")[1] = "1.5"
        with self.assertRaisesRegex(ValueError, "P1: missing"):
            self.verify()

    def test_antenna(self):
        zone = next(z for z in children(self.tree, "zone") if child(z, "keepout"))
        child(zone, "layers").remove("B.Cu")
        with self.assertRaisesRegex(ValueError, "keepout"):
            self.verify()

    def test_wrong_adc(self):
        pad = next(p for p in children(self.fps["U7"], "pad") if p[1] == "39")
        child(pad, "net")[-1] = "wrong"
        with self.assertRaisesRegex(ValueError, "ADC1"):
            self.verify()

    def test_gerber_missing_flashes(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "board-F_Mask.gbr"
            path.write_text("%FSLAX46Y46*%\n%MOMM*%\nM02*\n")
            with self.assertRaisesRegex(ValueError, "U7: missing"):
                check_flashes(path, self.tree)

    def test_gerber_formats(self):
        flashes = pads(self.tree, "F.Mask")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "board-F_Mask.gbr"
            for options in [{}, {"decimals": 5}, {"integer": 3, "decimals": 6, "inches": True}]:
                with self.subTest(**options):
                    path.write_text(gerber(flashes, **options))
                    self.assertEqual(check_flashes(path, self.tree), len(flashes))

    def test_rounded_apertures(self):
        # KiCad's RoundRect macro: radius, then four corner centres. A 0.875 x 0.95
        # pad with 0.21875 corners, as plotted, and the same pad turned 90 degrees.
        r, x, y = 0.21875, 0.21875, 0.25625
        for corners, size in [
            ([x, y, -x, y, -x, -y, x, -y], (0.875, 0.95)),
            ([y, x, -y, x, -y, -x, y, -x], (0.95, 0.875)),
        ]:
            got = aperture_size("layer.gbr", ("RoundRect", [r, *corners, 0]))
            self.assertAlmostEqual(got[0], size[0])
            self.assertAlmostEqual(got[1], size[1])
        with self.assertRaisesRegex(ValueError, "not supported"):
            aperture_size("layer.gbr", ("Outline5", [1.0]))

    def test_gerber_mutations(self):
        flashes = pads(self.tree, "F.Paste")
        i = next(i for i, f in enumerate(flashes) if f[0] == "U7")
        ref, x, y, w, h = flashes[i]
        cases = {
            "moved": flashes[:i] + [(ref, x + 0.01, y, w, h)] + flashes[i + 1 :],
            "resized": flashes[:i] + [(ref, x, y, w + 0.01, h)] + flashes[i + 1 :],
            "missing": flashes[:i] + flashes[i + 1 :],
            "extra paste": flashes + [("U5", x, y, w, h)],
            "unowned": flashes + [(None, x, y, w, h)],
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "board-F_Paste.gbr"
            for name, case in cases.items():
                with self.subTest(name):
                    path.write_text(gerber(case).replace("%TO.C,None*%\n", ""))
                    with self.assertRaises(ValueError):
                        check_flashes(path, self.tree)

    def test_rotation(self):
        # By hand: KiCad turns +90 degrees counterclockwise on screen, Y down.
        fp = ["footprint", "x", ["at", "10", "20", "90"]]
        self.assertEqual(tuple(round(v, 6) for v in absolute(fp, ["pad", "1", ["at", "1", "0"]])), (10, 19))
        fp[2][3] = "180"
        self.assertEqual(tuple(round(v, 6) for v in absolute(fp, ["pad", "1", ["at", "1", "2"]])), (9, 18))

    def test_drills(self):
        holes = expected_holes(self.tree)
        self.assertTrue(any(h[:2] != h[2:4] for h in holes["PTH"]), "expected slots")

        def excellon(holes, inches):
            unit = 25.4 if inches else 1.0
            tools = sorted({h[4] for h in holes})
            out = ["M48", "INCH" if inches else "METRIC"]
            out += [f"T{i + 1}C{d / unit:.4f}" for i, d in enumerate(tools)] + ["%", "G90", "G05"]
            for i, d in enumerate(tools):
                out.append(f"T{i + 1}")
                for x, y, x2, y2, dia in holes:
                    if dia != d:
                        continue
                    a = f"X{x / unit:.5f}Y{y / unit:.5f}"
                    b = f"X{x2 / unit:.5f}Y{y2 / unit:.5f}"
                    # Route-mode slots, as other Excellon writers emit them.
                    out += [a] if a == b else [f"G00{a}", "M15", f"G01{b}", "M16", "G05"]
            return "\n".join(out + ["M30", ""])

        with tempfile.TemporaryDirectory() as tmp:
            for inches in (False, True):
                for kind, found in holes.items():
                    (Path(tmp) / f"board-{kind}.drl").write_text(excellon(found, inches))
                check_drills(Path(tmp), self.tree)
            x, y, *rest = holes["NPTH"][0]
            moved = [(x + 0.02, y, x + 0.02, y, rest[-1])] + holes["NPTH"][1:]
            (Path(tmp) / "board-NPTH.drl").write_text(excellon(moved, False))
            with self.assertRaisesRegex(ValueError, "missing holes"):
                check_drills(Path(tmp), self.tree)

    def test_placement(self):
        parts, assembly, _ = self.catalog
        with tempfile.TemporaryDirectory() as tmp:
            def write(nudge, turn):
                rows = ["ref,val,package,posx,posy,rot,side"]
                for ref, fp in self.fps.items():
                    x, y, a = (float(v) for v in (child(fp, "at")[1:] + ["0"])[:3])
                    rows.append(f"{ref},v,p,{x + nudge:.4f},{-y:.4f},{a + turn:.4f},Top")
                (Path(tmp) / "positions.csv").write_text("\n".join(rows) + "\n")

            write(0.0005, -360)
            assembly_files(Path(tmp), self.fps, assembly, parts)
            write(0.01, 0)
            with self.assertRaisesRegex(ValueError, "incorrect placement"):
                assembly_files(Path(tmp), self.fps, assembly, parts)


class DrcTests(unittest.TestCase):
    def test_waivers(self):
        def finding(ref="USB1", gap=0.2225):
            return {
                "severity": "error",
                "type": "hole_clearance",
                "description": f"actual {gap} mm",
                "items": [
                    {"description": f"NPTH pad of {ref}"},
                    {"description": f"Pad A4 [5V] of {ref} on F.Cu"},
                ],
            }

        check_drc({"violations": [finding()], "unconnected_items": []})
        for findings in [[finding(), finding()], [finding("U5")], [finding(gap=0.19)]]:
            with self.assertRaises(ValueError):
                check_drc({"violations": findings, "unconnected_items": []})
        with self.assertRaises(ValueError):
            check_drc({"violations": [], "unconnected_items": [{}]})


if __name__ == "__main__":
    unittest.main()
