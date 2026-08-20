#!/usr/bin/env python3
"""
vectorize.py — rebuild the Anima Interiors logo as vector artwork.

The source is a raster render with a smooth metallic gradient.  It is separated
into a strict red mask plus four cumulative gold luminance bands, each traced
with potrace, then stacked back together: every band is a superset of the one
above it, so the tones nest without seams and the black detail inside the gold
stays as holes in the traced curves.

Outputs master.svg / master-transparent.svg and layers.json (consumed by
svg2cdr.py).  Requires potrace on PATH.

    python3 tools/vectorize.py <source-image> <out-dir>
"""
import json, re, subprocess, sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

SS = 4                     # supersample factor before tracing
CANVAS = 1024.0            # SVG user units per side

# painting order, bottom first: (key, id, colour)
LAYERS = [('bg', 'background',     '#000000'),
          ('rd', 'star-red',       '#C80607'),
          ('g1', 'gold-shadow',    '#8A5307'),
          ('g2', 'gold-mid',       '#D48C1F'),
          ('g3', 'gold-light',     '#F8C052'),
          ('g4', 'gold-specular',  '#FFF5B5')]

MIN_AREA = {'rd': 1200.0, 'g1': 200.0, 'g2': 200.0, 'g3': 200.0, 'g4': 120.0}


def masks(src: Path):
    im = Image.open(src).convert('RGB')
    n = im.size[0] * SS
    a = np.asarray(im.resize((n, n), Image.LANCZOS)).astype(np.int16)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    lum = 0.299 * r + 0.587 * g + 0.114 * b

    # red is the only hue where green and blue are both low *and* close together;
    # dark bronze gold has green well above blue, which is what separates them.
    red = (r > 90) & (g < 0.6 * r) & (b < 0.6 * r) & (np.abs(g - b) < 0.30 * r)
    gold = (lum > 48) & ~red
    return {'rd': (red, 3, 3),
            'g1': (gold, 2, 2),
            'g2': (gold & (lum >= 110), 2, 2),
            'g3': (gold & (lum >= 175), 2, 2),
            'g4': (gold & (lum >= 235), 2, 1)}


def despeckle(mask, open_px, close_px):
    img = Image.fromarray((mask * 255).astype(np.uint8), 'L')
    if open_px:
        img = img.filter(ImageFilter.MinFilter(open_px * 2 + 1)).filter(ImageFilter.MaxFilter(open_px * 2 + 1))
    if close_px:
        img = img.filter(ImageFilter.MaxFilter(close_px * 2 + 1)).filter(ImageFilter.MinFilter(close_px * 2 + 1))
    return np.asarray(img) > 127


TOKEN = re.compile(r'[MmLlCcVvHhZz]|-?\d+(?:\.\d+)?')


def parse_potrace(d: str, size: float):
    """potrace emits 10x coordinates under transform(0,H) scale(.1,-.1); bake it."""
    conv = lambda px, py: (px * 0.1, size - py * 0.1)
    toks = TOKEN.findall(d)
    subs, cur, cmd = [], None, None
    i = 0
    x = y = sx = sy = 0.0
    while i < len(toks):
        t = toks[i]
        if t.isalpha():
            cmd = t
            i += 1
        if cmd in 'Mm':
            nx, ny = float(toks[i]), float(toks[i + 1]); i += 2
            if cmd == 'm': nx, ny = nx + x, ny + y
            x, y = nx, ny; sx, sy = x, y
            cur = [('M', [conv(x, y)])]; subs.append(cur)
            cmd = 'l' if cmd == 'm' else 'L'
        elif cmd in 'Ll':
            nx, ny = float(toks[i]), float(toks[i + 1]); i += 2
            if cmd == 'l': nx, ny = nx + x, ny + y
            x, y = nx, ny; cur.append(('L', [conv(x, y)]))
        elif cmd in 'Vv':
            ny = float(toks[i]); i += 1
            y = ny + y if cmd == 'v' else ny
            cur.append(('L', [conv(x, y)]))
        elif cmd in 'Hh':
            nx = float(toks[i]); i += 1
            x = nx + x if cmd == 'h' else nx
            cur.append(('L', [conv(x, y)]))
        elif cmd in 'Cc':
            c = [float(v) for v in toks[i:i + 6]]; i += 6
            if cmd == 'c':
                c = [c[0] + x, c[1] + y, c[2] + x, c[3] + y, c[4] + x, c[5] + y]
            cur.append(('C', [conv(c[0], c[1]), conv(c[2], c[3]), conv(c[4], c[5])]))
            x, y = c[4], c[5]
        elif cmd in 'Zz':
            cur.append(('Z', [])); x, y = sx, sy
    return subs


def sub_area(sub):
    pts = [p for _, coords in sub for p in coords]
    if len(pts) < 3:
        return 0.0
    a = sum(pts[j][0] * pts[(j + 1) % len(pts)][1] - pts[(j + 1) % len(pts)][0] * pts[j][1]
            for j in range(len(pts)))
    return abs(a) / 2


def to_path(subs, scale):
    f = lambda p: f'{p[0] * scale:.2f} {p[1] * scale:.2f}'
    out = []
    for sub in subs:
        for kind, c in sub:
            out.append({'M': lambda: 'M' + f(c[0]),
                        'L': lambda: 'L' + f(c[0]),
                        'C': lambda: 'C' + f(c[0]) + ' ' + f(c[1]) + ' ' + f(c[2]),
                        'Z': lambda: 'Z'}[kind]())
    return ''.join(out)


def main(src, outdir):
    src, outdir = Path(src), Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    size = Image.open(src).size[0] * SS

    paths = {'bg': f'M0 0L{CANVAS:.0f} 0L{CANVAS:.0f} {CANVAS:.0f}L0 {CANVAS:.0f}Z'}
    for key, (mask, o, c) in masks(src).items():
        m = despeckle(mask, o, c)
        pbm, svg = outdir / f'{key}.pbm', outdir / f'{key}.svg'
        Image.fromarray(np.where(m, 0, 255).astype(np.uint8), 'L').convert('1').save(pbm)
        subprocess.run(['potrace', '-b', 'svg', '-a', '1.0', '-O', '0.5', '-t', '14',
                        '-u', '10', '--flat', '-o', str(svg), str(pbm)], check=True)
        d = re.findall(r'\sd="([^"]+)"', svg.read_text())[0]
        subs = [s for s in parse_potrace(d, float(size)) if sub_area(s) >= MIN_AREA[key]]
        paths[key] = to_path(subs, CANVAS / size)
        print(f'{key}: {len(subs)} sub-paths')

    def doc(background):
        body = []
        for key, name, colour in LAYERS:
            if key == 'bg' and not background:
                continue
            body.append(f'<g id="{name}" fill="{colour}" fill-rule="evenodd">'
                        f'<path d="{paths[key]}"/></g>')
        return ('<?xml version="1.0" encoding="UTF-8"?>\n'
                f'<svg xmlns="http://www.w3.org/2000/svg" width="{CANVAS:.0f}" '
                f'height="{CANVAS:.0f}" viewBox="0 0 {CANVAS:.0f} {CANVAS:.0f}">\n'
                '<title>Anima Interiors — logo</title>\n' + '\n'.join(body) + '\n</svg>\n')

    (outdir / 'master.svg').write_text(doc(True))
    (outdir / 'master-transparent.svg').write_text(doc(False))
    json.dump({key: {'id': name, 'color': colour, 'd': paths[key]}
               for key, name, colour in LAYERS}, open(outdir / 'layers.json', 'w'))
    print('wrote master.svg, master-transparent.svg, layers.json')


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
