#!/usr/bin/env python3
"""
restore_nets.py - put net assignments back on copper after `ato build`.

When a build adds pads to an existing net (new parts) or renames a net,
atopile 0.15.7 can reset the tracks, vias and zones of that net to <no net>.
The copper is still there, it just no longer belongs to anything, so DRC
reports a wall of unconnected items and shorts.

This copies the net of every segment / arc / via (matched by uuid) and every
zone (matched by name) from a reference board saved BEFORE the build onto the
freshly built board. Only items that are currently <no net> are touched.

Usage:
  python elec/tools/restore_nets.py <reference.kicad_pcb> [board.kicad_pcb]
         [--rename old=new ...] [--drop net ...]

  --rename  the build renamed a net (e.g. input_cap-power-hv=ldo_input_cap-power-hv)
  --drop    delete all tracks/vias of a net that no longer has a purpose
            (e.g. the nets of a removed connector)

Zones are not refilled; press B in KiCad or run DRC with --refill-zones.
"""
import re, sys

DEFAULT_PCB = "elec/layout/default/default.kicad_pcb"
ITEM = re.compile(r'^\t\((segment|arc|via)\n(?:\t\t.*\n)*?\t\)\n', re.M)
ZONE = re.compile(r'^\t\(zone\n\t\t\(net (\d+)\)\n\t\t\(net_name "([^"]*)"\)\n(?:\t\t.*\n)*?\t\t\(name "([^"]*)"\)', re.M)
NETDEF = re.compile(r'^\t\(net (\d+) "([^"]*)"\)$', re.M)
UUID = re.compile(r'\(uuid "([^"]+)"\)')
NET = re.compile(r'\(net (\d+)\)')


def main():
    args = sys.argv[1:]
    rename, drop, pos = {}, set(), []
    while args:
        a = args.pop(0)
        if a == "--rename":
            while args and not args[0].startswith("--"):
                k, v = args.pop(0).split("=", 1); rename[k] = v
        elif a == "--drop":
            while args and not args[0].startswith("--"):
                drop.add(args.pop(0))
        else:
            pos.append(a)
    if not pos:
        sys.exit(__doc__)
    ref_path, pcb_path = pos[0], (pos[1] if len(pos) > 1 else DEFAULT_PCB)
    ref = open(ref_path, encoding="utf-8", newline="").read().replace("\r\n", "\n")
    raw = open(pcb_path, encoding="utf-8", newline="").read()
    crlf = "\r\n" in raw
    pcb = raw.replace("\r\n", "\n")

    ref_names = {n: name for n, name in NETDEF.findall(ref)}
    new_nums = {name: n for n, name in NETDEF.findall(pcb)}
    new_names = {n: name for name, n in new_nums.items()}

    ref_item_net = {}
    for m in ITEM.finditer(ref):
        u, n = UUID.search(m.group(0)), NET.search(m.group(0))
        if u and n:
            ref_item_net[u.group(1)] = ref_names.get(n.group(1), "")
    ref_zone_net = {m.group(3): m.group(2) for m in ZONE.finditer(ref)}

    stats = {"restored": 0, "dropped": 0, "missing_net": 0}

    def fix_item(m):
        block = m.group(0)
        u, n = UUID.search(block), NET.search(block)
        if not (u and n):
            return block
        cur = new_names.get(n.group(1), "")
        want = ref_item_net.get(u.group(1), "")
        want = rename.get(want, want)
        if (cur or want) in drop:
            stats["dropped"] += 1
            return ""
        if n.group(1) != "0" or not want:
            return block
        if want not in new_nums:
            stats["missing_net"] += 1
            print(f"  net '{want}' no longer exists; left {m.group(1)} {u.group(1)} unassigned")
            return block
        stats["restored"] += 1
        return block[:n.start()] + f"(net {new_nums[want]})" + block[n.end():]

    pcb = ITEM.sub(fix_item, pcb)

    def fix_zone(m):
        if m.group(1) != "0":
            return m.group(0)
        want = ref_zone_net.get(m.group(3), "")
        want = rename.get(want, want)
        if not want or want not in new_nums:
            return m.group(0)
        print(f"  zone '{m.group(3)}' -> {want}")
        head = f'\t(zone\n\t\t(net {new_nums[want]})\n\t\t(net_name "{want}")\n'
        return head + m.group(0).split("\n", 3)[3]

    pcb = ZONE.sub(fix_zone, pcb)
    open(pcb_path, "w", encoding="utf-8", newline="").write(pcb.replace("\n", "\r\n") if crlf else pcb)
    print(f"restore_nets: {stats}")


if __name__ == "__main__":
    main()
