"""Correct known tscircuit 0.0.3388 KiCad export defects before verification."""

import re
import sys
from pathlib import Path


def replace(text, regex, replacement, expected):
    text, count = re.subn(regex, replacement, text, flags=re.MULTILINE)
    if count != expected:
        raise ValueError(
            f"export changed: expected {expected} matches for {regex}, got {count}"
        )
    return text


def finish(text):
    # Only edit inside the matching footprint. Fail closed on exporter changes.
    def fix(match):
        fp = match[0]
        if '(property "Reference" "U7"' in fp:
            # The temporary bridge also receives F.Mask and a duplicate UUID.
            fp = replace(
                fp,
                r'^    \(pad "41" smd rect\n      \(at [^\n]+\n      \(size 3\.7 3\.7\)\n'
                r'      \(layers F.Cu F.Mask\)\n      \(net \d+ "GND"\)\n      \(uuid [^\n]+\n    \)\n',
                "",
                1,
            )
        if '(property "Reference" "U5"' in fp:
            # Bare Tag-Connect contacts have no solder paste.
            fp = replace(
                fp,
                r'^    \(pad "" smd circle\n      \(at [^\n]+\n      \(size 0\.55118 0\.55118\)\n'
                r"      \(layers F.Paste\)\n      \(uuid [^\n]+\n    \)\n",
                "",
                10,
            )
        return fp

    text = re.sub(
        r"^  \(footprint\s+.*?^  \)$", fix, text, flags=re.MULTILINE | re.DOTALL
    )
    return replace(
        text,
        r"^    \(layers F\.Cu\)(?=\n    \(uuid [^\n]+\n    \(keepout)",
        "    (layers F.Cu B.Cu)",
        1,
    )


if __name__ == "__main__":
    source, dest = map(Path, sys.argv[1:])
    dest.write_text(finish(source.read_text()))
