#!/usr/bin/env python3
"""
svg2cdr.py — write a genuine CorelDRAW (.cdr) version-8 binary file.

A .cdr is a RIFF container ("RIFF" <size> "CDR8") holding CorelDRAW's own
chunks.  The chunk layouts implemented here follow the documented behaviour of
libcdr (the reverse-engineered CorelDRAW import filter used by Inkscape,
LibreOffice and Scribus), which is the reference for how a version-8 document
is laid out:

    RIFF ....  CDR8
      vrsn                     document version (800)
      DISP                     preview thumbnail (8-bit Windows DIB)
      LIST INFO  ICMT          document metadata
      LIST doc
        LIST fntt              font table (empty - the artwork is all curves)
        LIST filc  fild ...    fill styles, one per colour
        LIST arrt              arrow table (empty)
        LIST otlt  outl        outline style (id 1 = no outline)
        mcfg                   page size
      LIST page
        LIST gobj
          LIST layr
            flgs
            LIST lgob
              LIST obj  loda,bbox,trfd    one closed curve per shape
              ...

Distances are stored as signed 32-bit integers in 1/254000 inch; the page
origin is its centre, with y pointing up.
"""
import struct, re

UNIT = 254000.0            # CDR integer units per inch
VERSION = 800             # CorelDRAW 8; 900 emits a CorelDRAW 9 file instead

u16 = lambda v: struct.pack('<H', v & 0xffff)
u32 = lambda v: struct.pack('<I', v & 0xffffffff)
s32 = lambda v: struct.pack('<i', int(round(v)))
f64 = lambda v: struct.pack('<d', v)


def chunk(tag: bytes, data: bytes) -> bytes:
    """A RIFF chunk: 4-byte id, 4-byte length, payload, padded to even length."""
    return tag + u32(len(data)) + data + (b'\0' if len(data) & 1 else b'')


def lst(list_tag: bytes, payload: bytes, riff=False) -> bytes:
    """A RIFF LIST (or the outer RIFF): the length covers the list type too.

    List types are four characters; the short ones are space-padded ('doc ',
    'obj '), which is how CorelDRAW stores them.
    """
    assert len(list_tag) == 4, list_tag
    body = list_tag + payload
    return (b'RIFF' if riff else b'LIST') + u32(len(body)) + body


# --- style chunks -----------------------------------------------------------

def color(rgb: int, model: int = 0x05) -> bytes:
    """Colour reference: model (0x05 = RGB), palette, 4 reserved bytes, value."""
    return u16(model) + u16(0) + b'\0' * 4 + u32(rgb)


def fild(fill_id: int, rgb: int) -> bytes:
    """Solid fill style."""
    return chunk(b'fild', u32(fill_id) + u16(1) + b'\0' * 2 + color(rgb))


def outl_none(line_id: int = 1) -> bytes:
    """Outline style with lineType bit 0 set, i.e. 'no outline'."""
    d  = u32(line_id)
    d += u16(0x01) + u16(0) + u16(0)          # lineType(none), caps, join
    d += b'\0' * 2
    d += s32(0)                               # width
    d += u16(100) + b'\0' * 2                 # stretch 100%
    d += s32(0)                               # angle
    d += b'\0' * 52
    d += color(0)
    d += b'\0' * 16
    d += u16(0)                               # dash count
    d += b'\0' * 22                           # dash area (fixed 22 bytes)
    d += u32(0) + u32(0)                      # start / end arrow ids
    return chunk(b'outl', d)


def disp(png_path) -> bytes:
    """
    Preview thumbnail.  Every CorelDRAW-written file carries one, so include it:
    a 32-bit size field followed by a bottom-up 8-bit Windows DIB (40-byte
    BITMAPINFOHEADER, 256-entry BGRA palette, one byte per pixel).
    """
    from PIL import Image
    im = Image.open(png_path).convert('RGB').resize((128, 128), Image.LANCZOS)
    im = im.quantize(colors=256, method=Image.MEDIANCUT)
    w, h = im.size
    pal = im.getpalette()[:768]
    palette = b''.join(bytes((pal[i * 3 + 2], pal[i * 3 + 1], pal[i * 3], 0))
                       for i in range(256))
    rows = bytes(im.tobytes())
    stride = (w + 3) & ~3
    pixels = b''.join(rows[y * w:(y + 1) * w].ljust(stride, b'\0')
                      for y in range(h - 1, -1, -1))          # DIB rows run bottom-up

    hdr  = u32(40) + struct.pack('<ii', w, h) + u16(1) + u16(8)
    hdr += u32(0) + u32(len(pixels)) + struct.pack('<ii', 2835, 2835) + u32(256) + u32(256)
    dib = hdr + palette + pixels
    return chunk(b'DISP', u32(len(dib)) + dib)


def info(comment: bytes) -> bytes:
    return lst(b'INFO', chunk(b'ICMT', comment + b'\0'))


def flgs(value: int = 0) -> bytes:
    """Object/layer flags.  Bits 16-23 mark a page as one to skip, so leave
    them clear."""
    return chunk(b'flgs', u32(value))


def bbox(points) -> bytes:
    xs = [p[0] for p in points]; ys = [p[1] for p in points]
    return chunk(b'bbox', struct.pack('<iiii', min(xs), min(ys), max(xs), max(ys)))


def mcfg(width_in: float, height_in: float, version: int = VERSION) -> bytes:
    lead = b'\0' * 4 if version >= 900 else b''      # version 9 added four leading bytes
    return chunk(b'mcfg', lead + s32(width_in * UNIT) + s32(height_in * UNIT))


# --- object chunks ----------------------------------------------------------

def trfd(a=1.0, b=0.0, tx=0.0, c=0.0, d=1.0, ty=0.0) -> bytes:
    """Transform chunk; the matrix is stored as six IEEE doubles."""
    arg  = u16(0x08) + b'\0' * 6
    arg += f64(a) + f64(b) + f64(tx * UNIT) + f64(c) + f64(d) + f64(ty * UNIT)
    head_len = 12
    body = arg
    offsets = u32(head_len)                       # one argument, right after the header
    total = head_len + len(body) + len(offsets)
    return chunk(b'trfd', u32(total) + u32(1) + u32(head_len + len(body)) + body + offsets)


def loda(points, ptypes, fill_id, outline_id=1) -> bytes:
    """
    Shape chunk, type 0x03 ('line and curve').  Header is five 32-bit fields,
    then the argument blobs, then their offsets, then their types stored in
    reverse order (which is how the format encodes them).
    """
    coords = u16(len(points)) + b'\0' * 2
    coords += b''.join(s32(x) + s32(y) for x, y in points)
    coords += bytes(ptypes)

    args = [(0x1e, coords), (0x14, u32(fill_id)), (0x0a, u32(outline_id))]

    head_len = 20
    body, offsets = b'', []
    for _, blob in args:
        offsets.append(head_len + len(body))
        body += blob
        if len(body) & 1:                      # keep arguments 2-byte aligned
            body += b'\0'
    start_of_args = head_len + len(body)
    start_of_types = start_of_args + 4 * len(args)
    total = start_of_types + 4 * len(args)

    d  = u32(total) + u32(len(args)) + u32(start_of_args) + u32(start_of_types) + u32(0x03)
    d += body
    d += b''.join(u32(o) for o in offsets)
    d += b''.join(u32(t) for t, _ in reversed(args))
    return chunk(b'loda', d)


def obj(points, ptypes, fill_id) -> bytes:
    return lst(b'obj ', loda(points, ptypes, fill_id) + bbox(points) + trfd())


# --- SVG path -> CDR points -------------------------------------------------

TOKEN = re.compile(r'[MLCZmlcz]|-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?')

def path_to_points(d: str, to_cdr):
    """
    Convert an absolute SVG path into CDR's point list.  Point type bits:
      0x00 move, 0x40 line, 0xC0 bezier control point, 0x80 bezier end point,
      0x08 marks the last point of a closed sub-path.
    """
    toks = TOKEN.findall(d)
    pts, typ = [], []
    i, cmd, start_idx = 0, None, None

    def close():
        if start_idx is not None and typ:
            typ[-1] |= 0x08

    while i < len(toks):
        t = toks[i]
        if t.isalpha():
            cmd = t.upper(); i += 1
            if cmd == 'Z':
                close(); start_idx = None
                continue
        if cmd == 'M':
            close()
            pts.append(to_cdr(float(toks[i]), float(toks[i + 1]))); typ.append(0x00)
            start_idx = len(pts) - 1; i += 2
            cmd = 'L'
        elif cmd == 'L':
            pts.append(to_cdr(float(toks[i]), float(toks[i + 1]))); typ.append(0x40)
            i += 2
        elif cmd == 'C':
            for k in range(3):
                pts.append(to_cdr(float(toks[i + 2 * k]), float(toks[i + 2 * k + 1])))
                typ.append(0xC0 if k < 2 else 0x80)
            i += 6
        else:
            i += 1
    close()
    return pts, typ


def split_subpaths(d: str):
    """One CDR object per sub-path group is unnecessary; keep them together so
    holes still knock out (CorelDRAW fills curves with the even-odd rule)."""
    return d


def build(layers, page_w_in, page_h_in, art_size_units, preview=None, version=VERSION):
    """
    layers: list of (color_rgb, svg_path_d) in painting order (bottom first),
    coordinates in a top-left-origin square of `art_size_units`.

    CorelDRAW stores objects in reverse z-order — the first object chunk in the
    file is the top-most one — so the object list is written back to front.
    """
    sc = page_w_in / art_size_units
    half_w, half_h = page_w_in / 2.0, page_h_in / 2.0

    def to_cdr(x, y):
        return (int(round((x * sc - half_w) * UNIT)),
                int(round((half_h - y * sc) * UNIT)))

    fills, drawn = b'', []
    for idx, (rgb, d) in enumerate(layers, start=1):
        fills += fild(idx, rgb)
        pts, typ = path_to_points(d, to_cdr)
        drawn.append(obj(pts, typ, idx))
    objects = b''.join(reversed(drawn))

    doc = lst(b'doc ', lst(b'fntt', b'') + lst(b'filc', fills)
                       + lst(b'arrt', b'') + lst(b'otlt', outl_none(1))
                       + mcfg(page_w_in, page_h_in, version))
    page = lst(b'page', lst(b'gobj', lst(b'layr', flgs(0) + lst(b'lgob', objects))))
    payload = chunk(b'vrsn', u16(version))
    if preview:
        payload += disp(preview)
    payload += info(b'Anima Interiors logo') + doc + page
    return lst(b'CDR%d' % (version // 100), payload, riff=True)


if __name__ == '__main__':
    import json, sys
    src, out = sys.argv[1], sys.argv[2]
    data = json.load(open(src))
    order = ['bg', 'rd', 'g1', 'g2', 'g3', 'g4']
    layers = [(int(data[n]['color'].lstrip('#'), 16), data[n]['d'])
              for n in order if n in data]
    preview = sys.argv[3] if len(sys.argv) > 3 else None
    version = int(sys.argv[4]) if len(sys.argv) > 4 else VERSION
    blob = build(layers, 200 / 25.4, 200 / 25.4, 1024.0, preview, version)
    open(out, 'wb').write(blob)
    print(f'{out}: {len(blob)} bytes, {len(layers)} objects')
