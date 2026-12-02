#!/usr/bin/env python3
"""A dog-bone's via is a layer joint, not a stub tip.

A BGA dog-bone escape is pad -> F.Cu leg -> via -> inner-layer stub. Free
ends were found per layer, so the via end of the F.Cu leg and the via end of
the inner stub each looked like a degree-1 tip, and the via came back as a
free end beside the stub's real tip. On a pair the via sorted first;
route_diff took it (on F.Cu) as the pair's terminal, and the solo source
switch then pulled the dog-bone legs onto the stub layer and dropped a
via into each ball -- DRC-clean and connected, so no checker saw it.

  A. find_stub_free_ends on the dog-bone group returns only the stub tip; a
     lone stub still returns its own end; a group with nothing dangling
     (pad -> via -> pad) keeps its old answer rather than none.
  B. route_diff on a one-pair board with a dog-bone at each end leaves the
     dog-bones on F.Cu: no layer swap and no via-in-pad.

    python3 tests/test_via_joint_not_stub_tip.py
"""
import contextlib
import io
import os
import subprocess
import sys
import tempfile
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'py_router'))

from connectivity import find_stub_free_ends  # noqa: E402
from kicad_parser import parse_kicad_pcb  # noqa: E402

fails = []


def check(name, cond, detail=''):
    print(("  ok  " if cond else " FAIL ") + name + (f"  {detail}" if detail else ''))
    if not cond:
        fails.append(name)


def _seg(x1, y1, x2, y2, layer):
    return SimpleNamespace(start_x=x1, start_y=y1, end_x=x2, end_y=y2,
                           width=0.15, layer=layer, net_id=1)


def _pad(x, y):
    return SimpleNamespace(global_x=x, global_y=y, net_id=1)


print("A. find_stub_free_ends treats a cross-layer meeting as a joint")
dogbone = [_seg(5, 9, 5.5, 9.5, 'F.Cu'), _seg(5.5, 9.5, 11, 9.5, 'In1.Cu')]
ends = find_stub_free_ends(dogbone, [_pad(5, 9)])
check("dog-bone: only the stub tip is free", ends == [(11.0, 9.5, 'In1.Cu')], str(ends))

lone = [_seg(5, 9, 5.5, 9.5, 'F.Cu')]
ends = find_stub_free_ends(lone, [_pad(5, 9)])
check("a lone stub still reports its end", ends == [(5.5, 9.5, 'F.Cu')], str(ends))

bridge = [_seg(5, 9, 5.5, 9.5, 'F.Cu'), _seg(5.5, 9.5, 6, 9, 'B.Cu')]
ends = find_stub_free_ends(bridge, [_pad(5, 9), _pad(6, 9)])
check("pad -> via -> pad (no tip) falls back to the joint",
      sorted(e[2] for e in ends) == ['B.Cu', 'F.Cu'] and
      all((e[0], e[1]) == (5.5, 9.5) for e in ends), str(ends))


HEAD = '''(kicad_pcb (version 20240108) (generator test)
 (general (thickness 1.6))
 (layers (0 "F.Cu" signal) (1 "In1.Cu" signal) (2 "In2.Cu" signal) (31 "B.Cu" signal) (44 "Edge.Cuts" user))
 (net 0 "")
 (net 1 "D_P")
 (net 2 "D_N")
 (gr_rect (start 0 0) (end 30 20) (layer "Edge.Cuts") (width 0.1))
'''


def _fp(ref, x0, y0):
    return (f' (footprint "t:bga" (layer "F.Cu") (at {x0} {y0})\n'
            f'  (property "Reference" "{ref}" (at 0 -4) (layer "F.SilkS"))\n'
            '  (pad "P" smd circle (at 0 0) (size 0.4 0.4) (layers "F.Cu" "F.Mask") (net 1 "D_P"))\n'
            '  (pad "N" smd circle (at 0 1) (size 0.4 0.4) (layers "F.Cu" "F.Mask") (net 2 "D_N"))\n'
            ' )\n')


def _dogbone(x0, y0, sgn, net):
    vx, vy, tip = x0 + 0.5 * sgn, y0 + 0.5, x0 + 6 * sgn
    return (f' (segment (start {x0} {y0}) (end {vx} {vy}) (width 0.15) (layer "F.Cu") (net {net}))\n'
            f' (via (at {vx} {vy}) (size 0.45) (drill 0.2) (layers "F.Cu" "B.Cu") (net {net}))\n'
            f' (segment (start {vx} {vy}) (end {tip} {vy}) (width 0.15) (layer "In1.Cu") (net {net}))\n')


BOARD = HEAD + _fp("U1", 5, 9) + _fp("U2", 25, 9)
for _x0, _sgn in ((5, 1), (25, -1)):
    BOARD += _dogbone(_x0, 9, _sgn, 1) + _dogbone(_x0, 10, _sgn, 2)
BOARD += ')\n'

print("B. route_diff keeps the dog-bones where they are")
with tempfile.TemporaryDirectory(prefix='tvj_') as d:
    src, out = os.path.join(d, 'b.kicad_pcb'), os.path.join(d, 'out.kicad_pcb')
    open(src, 'w').write(BOARD)
    r = subprocess.run(
        [sys.executable, '-X', 'utf8', 'py_router/route_diff.py', src,
         '--output', out, '--nets', 'D_*',
         '--layers', 'F.Cu', 'In1.Cu', 'In2.Cu', 'B.Cu',
         '--track-width', '0.15', '--clearance', '0.1',
         '--via-size', '0.45', '--via-drill', '0.2', '--grid-step', '0.1'],
        cwd=ROOT, capture_output=True, text=True, encoding='utf-8', errors='replace')
    log = r.stdout + r.stderr
    check("route_diff routes the pair", 'Diff pairs:    1/1 routed' in log,
          '' if 'Diff pairs:    1/1 routed' in log else log[-400:])
    check("no layer switch at the source", 'source switch' not in log,
          next((l.strip() for l in log.splitlines() if 'source switch' in l), ''))
    if os.path.isfile(out):
        with contextlib.redirect_stdout(io.StringIO()):
            pcb = parse_kicad_pcb(out)
        pads = [(p.global_x, p.global_y) for p in pcb.pads_by_net.get(1, []) +
                pcb.pads_by_net.get(2, [])]
        in_pad = [(v.x, v.y) for v in pcb.vias
                  if any(abs(v.x - px) < 0.2 and abs(v.y - py) < 0.2 for px, py in pads)]
        check("no via dropped into a ball", not in_pad, str(in_pad))
        legs = [s for s in pcb.segments
                if any(abs(s.start_x - px) < 1e-6 and abs(s.start_y - py) < 1e-6
                       for px, py in pads)
                and abs(abs(s.end_x - s.start_x) - 0.5) < 1e-6]
        check("the four dog-bone legs stay on F.Cu",
              len(legs) == 4 and all(s.layer == 'F.Cu' for s in legs),
              str([(s.start_x, s.start_y, s.layer) for s in legs]))
    else:
        check("route_diff wrote a board", False)

print("FAIL" if fails else "PASS", f"({len(fails)} failure(s))" if fails else '')
sys.exit(1 if fails else 0)
