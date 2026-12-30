"""Unicode font registration for PDF output.

ReportLab's built-in Type 1 fonts (Helvetica, Courier) only encode WinAnsi
(cp1252), so Greek, Cyrillic and other non-Latin text renders as missing-glyph
boxes. This module locates a TrueType family with broad Unicode coverage on
the host (DejaVu Sans, Noto Sans, Liberation Sans, Arial, ...), registers it
with ReportLab and returns the logical font names to use in paragraph styles.

Resolution order:
1. Explicit files from ``core.pdf.fonts`` in config.yml (``regular`` required).
2. ``core.pdf.font_dir`` / ``DRUPAL_NEWS_PDF_FONT_DIR`` directories.
3. Well-known system font directories, probed for Greek coverage.
4. WinAnsi fallback (Helvetica/Courier) with a warning.
"""

import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# Logical faces used by the PDF styles.
FACES = ("regular", "bold", "italic", "bold_italic", "mono", "mono_bold")

# Glyphs a font must provide to be considered Unicode-capable (Greek sample
# plus punctuation the summaries use).
PROBE_CHARS = "αάΑΆΩώϊϋ•–—…"

# ReportLab standard fonts: WinAnsi only, used as the last resort.
WINANSI_FALLBACK: Dict[str, str] = {
    "regular": "Helvetica",
    "bold": "Helvetica-Bold",
    "italic": "Helvetica-Oblique",
    "bold_italic": "Helvetica-BoldOblique",
    "mono": "Courier",
    "mono_bold": "Courier-Bold",
}

# (family label, proportional faces, monospace faces). Each face lists the
# candidate file names (first match wins). Every family covers Greek.
_FAMILIES: List[Tuple[str, Dict[str, List[str]], Dict[str, List[str]]]] = [
    (
        "DejaVu Sans",
        {
            "regular": ["DejaVuSans.ttf"],
            "bold": ["DejaVuSans-Bold.ttf"],
            "italic": ["DejaVuSans-Oblique.ttf"],
            "bold_italic": ["DejaVuSans-BoldOblique.ttf"],
        },
        {
            "regular": ["DejaVuSansMono.ttf"],
            "bold": ["DejaVuSansMono-Bold.ttf"],
            "italic": ["DejaVuSansMono-Oblique.ttf"],
            "bold_italic": ["DejaVuSansMono-BoldOblique.ttf"],
        },
    ),
    (
        "Noto Sans",
        {
            "regular": ["NotoSans-Regular.ttf"],
            "bold": ["NotoSans-Bold.ttf"],
            "italic": ["NotoSans-Italic.ttf"],
            "bold_italic": ["NotoSans-BoldItalic.ttf"],
        },
        {
            "regular": ["NotoSansMono-Regular.ttf"],
            "bold": ["NotoSansMono-Bold.ttf"],
            "italic": ["NotoSansMono-Italic.ttf"],
            "bold_italic": ["NotoSansMono-BoldItalic.ttf"],
        },
    ),
    (
        "Liberation Sans",
        {
            "regular": ["LiberationSans-Regular.ttf"],
            "bold": ["LiberationSans-Bold.ttf"],
            "italic": ["LiberationSans-Italic.ttf"],
            "bold_italic": ["LiberationSans-BoldItalic.ttf"],
        },
        {
            "regular": ["LiberationMono-Regular.ttf"],
            "bold": ["LiberationMono-Bold.ttf"],
            "italic": ["LiberationMono-Italic.ttf"],
            "bold_italic": ["LiberationMono-BoldItalic.ttf"],
        },
    ),
    (
        "Roboto",
        {
            "regular": ["Roboto-Regular.ttf"],
            "bold": ["Roboto-Bold.ttf"],
            "italic": ["Roboto-Italic.ttf"],
            "bold_italic": ["Roboto-BoldItalic.ttf"],
        },
        {
            "regular": ["RobotoMono-Regular.ttf"],
            "bold": ["RobotoMono-Bold.ttf"],
            "italic": ["RobotoMono-Italic.ttf"],
            "bold_italic": ["RobotoMono-BoldItalic.ttf"],
        },
    ),
    (
        "FreeSans",
        {
            "regular": ["FreeSans.ttf"],
            "bold": ["FreeSansBold.ttf"],
            "italic": ["FreeSansOblique.ttf"],
            "bold_italic": ["FreeSansBoldOblique.ttf"],
        },
        {
            "regular": ["FreeMono.ttf"],
            "bold": ["FreeMonoBold.ttf"],
            "italic": ["FreeMonoOblique.ttf"],
            "bold_italic": ["FreeMonoBoldOblique.ttf"],
        },
    ),
    (
        "Ubuntu",
        {
            "regular": ["Ubuntu-Regular.ttf"],
            "bold": ["Ubuntu-Bold.ttf"],
            "italic": ["Ubuntu-Italic.ttf"],
            "bold_italic": ["Ubuntu-BoldItalic.ttf"],
        },
        {
            "regular": ["UbuntuMono-Regular.ttf"],
            "bold": ["UbuntuMono-Bold.ttf"],
            "italic": ["UbuntuMono-Italic.ttf"],
            "bold_italic": ["UbuntuMono-BoldItalic.ttf"],
        },
    ),
    (
        "Open Sans",
        {
            "regular": ["OpenSans-Regular.ttf"],
            "bold": ["OpenSans-Bold.ttf"],
            "italic": ["OpenSans-Italic.ttf"],
            "bold_italic": ["OpenSans-BoldItalic.ttf"],
        },
        {},
    ),
    (
        "Arial",
        {
            "regular": ["arial.ttf", "Arial.ttf"],
            "bold": ["arialbd.ttf", "Arial Bold.ttf"],
            "italic": ["ariali.ttf", "Arial Italic.ttf"],
            "bold_italic": ["arialbi.ttf", "Arial Bold Italic.ttf"],
        },
        {
            "regular": ["cour.ttf", "Courier New.ttf"],
            "bold": ["courbd.ttf", "Courier New Bold.ttf"],
            "italic": ["couri.ttf", "Courier New Italic.ttf"],
            "bold_italic": ["courbi.ttf", "Courier New Bold Italic.ttf"],
        },
    ),
    (
        "Segoe UI",
        {
            "regular": ["segoeui.ttf"],
            "bold": ["segoeuib.ttf"],
            "italic": ["segoeuii.ttf"],
            "bold_italic": ["segoeuiz.ttf"],
        },
        {
            "regular": ["consola.ttf"],
            "bold": ["consolab.ttf"],
            "italic": ["consolai.ttf"],
            "bold_italic": ["consolaz.ttf"],
        },
    ),
    (
        "Tahoma",
        {
            "regular": ["tahoma.ttf"],
            "bold": ["tahomabd.ttf"],
        },
        {},
    ),
]


@dataclass
class PdfFontSet:
    """Logical face -> ReportLab font name, plus provenance for diagnostics."""

    names: Dict[str, str] = field(default_factory=dict)
    family: str = "Helvetica (WinAnsi only)"
    regular_path: Optional[Path] = None
    is_fallback: bool = True

    def __getitem__(self, face: str) -> str:
        return self.names[face]


_CACHE: Dict[Any, PdfFontSet] = {}


def reset_font_cache() -> None:
    """Clear the resolved-font cache (used by tests and config reloads)."""
    _CACHE.clear()


def default_font_roots(font_dir: Optional[str] = None) -> List[Path]:
    """Return existing font directories in priority order."""
    roots: List[Path] = []
    home = Path.home()

    for candidate in (font_dir, os.getenv("DRUPAL_NEWS_PDF_FONT_DIR")):
        if candidate:
            roots.append(Path(str(candidate)).expanduser())

    if sys.platform.startswith("win"):
        windows = Path(os.getenv("WINDIR", r"C:\Windows"))
        local = Path(os.getenv("LOCALAPPDATA", str(home / "AppData" / "Local")))
        roots.extend(
            [
                home / "AppData" / "Local" / "Microsoft" / "Windows" / "Fonts",
                local / "Microsoft" / "Windows" / "Fonts",
                windows / "Fonts",
            ]
        )
    elif sys.platform == "darwin":
        roots.extend(
            [
                home / "Library" / "Fonts",
                Path("/Library/Fonts"),
                Path("/System/Library/Fonts/Supplemental"),
                Path("/System/Library/Fonts"),
            ]
        )
    else:
        roots.extend(
            [
                home / ".local" / "share" / "fonts",
                home / ".fonts",
                Path("/usr/local/share/fonts"),
                Path("/usr/share/fonts"),
                Path("/usr/X11R6/lib/X11/fonts/TTF"),
            ]
        )

    # matplotlib ships a full DejaVu family; a reliable fallback in many envs.
    # Locate it without importing matplotlib (no cache-dir side effects).
    try:
        import importlib.util

        spec = importlib.util.find_spec("matplotlib")
        if spec and spec.origin:
            roots.append(Path(spec.origin).parent / "data" / "fonts" / "ttf")
    except Exception:
        pass

    seen = set()
    existing: List[Path] = []
    for root in roots:
        key = str(root)
        if root.is_dir() and key not in seen:
            seen.add(key)
            existing.append(root)
    return existing


def index_font_files(roots: List[Path]) -> Dict[str, Path]:
    """Map lower-cased file name -> path for all TTF files under roots.

    Only TrueType outlines are indexed; ReportLab cannot embed CFF-based
    OpenType (.otf) files.
    """
    index: Dict[str, Path] = {}
    for root in roots:
        for dirpath, _dirnames, filenames in os.walk(root):
            for filename in filenames:
                if not filename.lower().endswith(".ttf"):
                    continue
                index.setdefault(filename.lower(), Path(dirpath) / filename)
    return index


def _has_unicode_coverage(path: Path) -> bool:
    """Return True when the TTF provides every probe glyph."""
    try:
        from reportlab.pdfbase.ttfonts import TTFontFile

        face = TTFontFile(str(path))
        cmap = face.charToGlyph
        return all(ord(char) in cmap for char in PROBE_CHARS)
    except Exception:
        return False


def _pick_family(index: Dict[str, Path], faces: Dict[str, List[str]]) -> Dict[str, Path]:
    """Resolve a face map against the file index (missing faces omitted)."""
    found: Dict[str, Path] = {}
    for face, alternatives in faces.items():
        for filename in alternatives:
            path = index.get(filename.lower())
            if path is not None:
                found[face] = path
                break
    return found


def pick_font_family(
    roots: List[Path], require_unicode: bool = True
) -> Tuple[str, Dict[str, Path]]:
    """Find the first family under roots that covers the probe glyphs.

    Args:
        roots: Font directories to index, in priority order.
        require_unicode: When True, skip families whose regular face lacks
            Greek coverage.

    Returns:
        (family label, face -> path) or ``("", {})`` when nothing matches.
    """
    index = index_font_files(roots)
    if not index:
        return "", {}

    for label, sans, mono in _FAMILIES:
        found = _pick_family(index, sans)
        regular = found.get("regular")
        if regular is None:
            continue
        if require_unicode and not _has_unicode_coverage(regular):
            continue
        found_mono = _pick_family(index, mono) if mono else {}
        if found_mono.get("regular"):
            found["mono"] = found_mono["regular"]
            if found_mono.get("bold"):
                found["mono_bold"] = found_mono["bold"]
        return label, found

    return "", {}


def _resolve_explicit(fonts: Dict[str, Any]) -> Dict[str, Path]:
    """Resolve ``core.pdf.fonts`` entries to existing, loadable TTF files."""
    resolved: Dict[str, Path] = {}
    for face in FACES:
        value = fonts.get(face)
        if not value:
            continue
        path = Path(str(value)).expanduser()
        if not path.is_file():
            print(f"Warning: PDF font file not found for '{face}': {path}")
            continue
        if not _is_loadable(path):
            print(f"Warning: PDF font file is not a usable TrueType font: {path}")
            continue
        resolved[face] = path
    return resolved if resolved.get("regular") else {}


def _is_loadable(path: Path) -> bool:
    try:
        from reportlab.pdfbase.ttfonts import TTFontFile

        TTFontFile(str(path))
        return True
    except Exception:
        return False


def _slug(label: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "", label) or "Custom"


def _register(files: Dict[str, Path], family: str) -> PdfFontSet:
    """Register the resolved faces with ReportLab and map logical names."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    regular = files["regular"]
    resolved = {
        "regular": regular,
        "bold": files.get("bold", regular),
        "italic": files.get("italic", regular),
        "bold_italic": files.get("bold_italic", files.get("bold", regular)),
        "mono": files.get("mono", regular),
        "mono_bold": files.get("mono_bold", files.get("mono", files.get("bold", regular))),
    }

    names: Dict[str, str] = {}
    by_path: Dict[Path, str] = {}
    for face in FACES:
        path = resolved[face]
        name = by_path.get(path)
        if name is None:
            name = f"DrupalNews{_slug(family)}-{face}"
            try:
                pdfmetrics.registerFont(TTFont(name, str(path)))
            except Exception as exc:
                if face == "regular":
                    raise RuntimeError(f"cannot register PDF font {path}: {exc}") from exc
                print(f"Warning: cannot register PDF font {path}: {exc}")
                names[face] = names["regular"]  # unreadable face: degrade to regular
                continue
            by_path[path] = name
        names[face] = name

    pdfmetrics.registerFontFamily(
        family=names["regular"],
        normal=names["regular"],
        bold=names["bold"],
        italic=names["italic"],
        boldItalic=names["bold_italic"],
    )
    return PdfFontSet(names=names, family=family, regular_path=regular, is_fallback=False)


def register_pdf_fonts(
    font_config: Optional[Dict[str, Any]] = None, search_system: bool = True
) -> PdfFontSet:
    """Register a Unicode font family for ReportLab and return its names.

    Args:
        font_config: Optional ``core.pdf`` section (``font_dir``, ``fonts``).
        search_system: Also search well-known system font directories.

    Returns:
        PdfFontSet with ``names`` keyed by FACES. Falls back to the WinAnsi
        standard fonts (with a warning) when no Unicode font is available.
    """
    font_config = font_config or {}
    explicit = font_config.get("fonts") or {}
    if not isinstance(explicit, dict):
        explicit = {}
    explicit = {k: str(v) for k, v in explicit.items() if v}
    font_dir = font_config.get("font_dir")

    cache_key = (str(font_dir or ""), tuple(sorted(explicit.items())), search_system)
    if cache_key in _CACHE:
        return _CACHE[cache_key]

    result: Optional[PdfFontSet] = None

    if explicit.get("regular"):
        files = _resolve_explicit(explicit)
        if files:
            result = _try_register(files, f"Custom ({files['regular'].stem})")

    if result is None and search_system:
        roots = default_font_roots(str(font_dir) if font_dir else None)
        family, files = pick_font_family(roots)
        if family:
            result = _try_register(files, family)

    if result is None:
        print(
            "Warning: no Unicode TrueType font found; PDF uses Helvetica, which "
            "cannot render Greek/Cyrillic text. Install DejaVu Sans or Noto Sans, "
            "or set core.pdf.font_dir / core.pdf.fonts in config.yml."
        )
        result = PdfFontSet(names=dict(WINANSI_FALLBACK))

    _CACHE[cache_key] = result
    return result


def _try_register(files: Dict[str, Path], family: str) -> Optional[PdfFontSet]:
    """Register a family, returning None (with a warning) when it fails."""
    try:
        return _register(files, family)
    except Exception as exc:
        print(f"Warning: skipping PDF font family '{family}': {exc}")
        return None
