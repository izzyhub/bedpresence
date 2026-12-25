"""Generate zener/catalog.zen from elec/catalog/parts.json.

The catalog is the single source of part identity: MPN, manufacturer, LCSC
number, land pattern and value. The Zener components load it instead of
repeating it, and the passives choose a part from it by value and package.

Usage:
  python3 elec/tools/sync_catalog.py           # rewrite zener/catalog.zen
  python3 elec/tools/sync_catalog.py --check   # exit 1 if it is out of date
"""

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CATALOG = ROOT / "elec/catalog/parts.json"
OUTPUT = ROOT / "zener/catalog.zen"
VALUE = re.compile(r"([\d.]+)\s*([pnuµmkM]?)(Ω|F)\s*±\s*([\d.]+)%")


def entry(mpn, part):
    """The catalog record in the form the Zener components use."""
    kind = package = value = ""
    if part["value"]:
        match = VALUE.fullmatch(part["value"])
        if not match:
            raise ValueError(f"{mpn}: cannot convert value {part['value']!r}")
        number, prefix, unit, tolerance = match.groups()
        prefix = prefix.replace("µ", "u")
        kind = "resistor" if unit == "Ω" else "capacitor"
        # Zener's unit parser: "4.02k 1%", "100nF 10%".
        value = f"{number}{prefix}{'' if unit == 'Ω' else 'F'} {tolerance}%"
        package_match = re.fullmatch(r"[RC](\d{4})", part["footprint"])
        if not package_match:
            raise ValueError(f"{mpn}: no package size in footprint {part['footprint']!r}")
        package = package_match[1]
    return {
        "manufacturer": part["manufacturer"],
        "lcsc": part["lcsc"],
        "footprint": part["footprint"],
        "type": kind,
        "package": package,
        "value": value,
    }


def render():
    parts = json.loads(CATALOG.read_text())
    lines = [
        "# Generated from elec/catalog/parts.json by elec/tools/sync_catalog.py.",
        "# Do not edit: change the catalog, then run `nix run .#zener-build`.",
        "",
        "PARTS = {",
    ]
    for mpn in sorted(parts):
        if parts[mpn].get("footprint_only"):
            continue
        # JSON strings and objects are valid Starlark.
        lines.append(f"    {json.dumps(mpn)}: {json.dumps(entry(mpn, parts[mpn]), ensure_ascii=False)},")
    return "\n".join(lines + ["}", ""])


def main(argv):
    text = render()
    if "--check" in argv:
        if not OUTPUT.exists() or OUTPUT.read_text() != text:
            sys.exit(f"{OUTPUT.relative_to(ROOT)} is out of date: run nix run .#zener-build")
        return 0
    OUTPUT.write_text(text)
    print(f"wrote {OUTPUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
