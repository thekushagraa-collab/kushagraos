# Anima Interiors — logo vectorisation

The supplied logo was a 1024 × 1024 raster (JPEG). It has been rebuilt as true
vector artwork and delivered as a native CorelDRAW file plus the usual print and
web formats.

## Deliverables — `deliverables/`

| File | Format | Use |
|---|---|---|
| `anima-interiors-logo.cdr` | CorelDRAW v8 (RIFF/`CDR8`), 200 × 200 mm | the client's working file |
| `anima-interiors-logo-coreldraw9.cdr` | CorelDRAW v9 (RIFF/`CDR9`) | identical artwork, newer container — try this if the v8 file is refused |
| `anima-interiors-logo.ai` | Illustrator (PDF-compatible) | opens natively in CorelDRAW **and** Illustrator |
| `anima-interiors-logo.pdf` | vector PDF | press-ready; imports into CorelDRAW, Illustrator, InDesign |
| `anima-interiors-logo.eps` | vector EPS | older print workflows |
| `anima-interiors-logo.svg` | SVG, black background | web, and the editable master |
| `anima-interiors-logo-transparent.svg` | SVG, no background | placing over other artwork |
| `anima-interiors-logo-2048.png` | PNG, black background | previews, presentations |
| `anima-interiors-logo-transparent-2048.png` | PNG, alpha | overlays |

## Structure

The artwork is five stacked objects, each a single closed compound curve filled
with a flat colour, drawn bottom to top:

| Object | Colour | Role |
|---|---|---|
| `background` | `#000000` | full-page black panel — delete it for a transparent lockup |
| `star-red` | `#C80607` | the six-pointed star |
| `gold-shadow` | `#8A5307` | full gold silhouette |
| `gold-mid` | `#D48C1F` | mid tone |
| `gold-light` | `#F8C052` | highlight |
| `gold-specular` | `#FFF5B5` | brightest catch-lights |

The original's smooth metallic gradient is reproduced as four stacked gold tones.
That keeps the file resolution-independent and printable in flat inks, and it is
how metallic renders are normally separated for vector output. Colours are RGB,
sampled from the source; convert to CMYK or to spot inks in CorelDRAW against
the intended press profile before printing.

## How the .cdr was produced — `tools/svg2cdr.py`

No CorelDRAW licence or Corel-authored converter was involved, and nothing was
uploaded to a third-party service — the client's mark never left this machine.
`.cdr` is a proprietary RIFF container, so the writer emits the chunk structure
directly:

```
RIFF .... CDR8
  vrsn                      document version (800)
  DISP                      preview thumbnail (8-bit Windows DIB)
  LIST INFO  ICMT           document metadata
  LIST doc
    LIST fntt               font table (empty — the artwork is all curves)
    LIST filc  fild ...     solid fill styles, one per colour
    LIST arrt               arrow table (empty)
    LIST otlt  outl         outline style (none)
    mcfg                    page size
  LIST page
    LIST gobj
      LIST layr
        flgs
        LIST lgob
          LIST obj  loda,bbox,trfd    one closed curve per colour layer
```

Geometry is stored as 32-bit integers in 1/254000 inch, measured from the centre
of the page, and objects are written in reverse z-order — both are CorelDRAW's
own conventions. The layouts follow the documented behaviour of
[libcdr](https://gitlab.freedesktop.org/libreoffice/libcdr), the CorelDRAW
import filter used by Inkscape, LibreOffice and Scribus.

## Verification

The generated `.cdr` was read back with libcdr (`cdr2xhtml`, and an Inkscape
import) and rendered: all six objects, their curves, fills and page size come
back correctly, and the result is pixel-identical to the SVG master (2 of
1,048,576 pixels differ, by 9/255, from anti-aliasing).

That confirms the file is a well-formed CorelDRAW document as far as any
open-source tool can judge. It could **not** be tested in CorelDRAW itself —
CorelDRAW is Windows/macOS-only and this was built on Linux — and CorelDRAW's own
importer is stricter than libcdr about container details that are not publicly
documented. Two versions are supplied for that reason.

If neither `.cdr` opens, the reliable route to a native file is one save-as
inside CorelDRAW: **File → Open** `anima-interiors-logo.ai` (or the PDF), then
**File → Save As → CDR**. The artwork is identical either way — that step just
re-encodes the container with Corel's own writer.

## Source

`source/anima-interiors-logo-original.jpg` — the raster the vectors were traced
from.
