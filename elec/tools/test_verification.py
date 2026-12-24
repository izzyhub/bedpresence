"""Mutation tests for errors that a successful generator can hide."""

import json
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

from bedpresence import check_board, check_drc
from netlist import child, children, compare, parse_sexpr, pcb_data, properties
from verify import REFERENCE, ROOT, check_flashes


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
            path = Path(tmp) / "F_Mask.gbr"
            path.write_text("%FSLAX46Y46*%\n%MOMM*%\nM02*\n")
            with self.assertRaisesRegex(ValueError, "mask/paste"):
                check_flashes(path, self.fps["U7"])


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
