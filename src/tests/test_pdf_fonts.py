"""Tests for Unicode PDF font registration and PDF rendering."""

from pathlib import Path

import pytest
import reportlab
from reportlab import rl_config
from reportlab.lib.fonts import tt2ps
from reportlab.pdfbase import pdfmetrics

from drupal_news.output_formatter import markdown_to_pdf
from drupal_news.utils import pdf_fonts
from drupal_news.utils.pdf_fonts import (
    FACES,
    WINANSI_FALLBACK,
    pick_font_family,
    register_pdf_fonts,
    reset_font_cache,
)

# Bitstream Vera ships with ReportLab but has no Greek glyphs.
REPORTLAB_FONTS = Path(reportlab.__file__).parent / "fonts"


@pytest.fixture(autouse=True)
def _clean_cache():
    reset_font_cache()
    yield
    reset_font_cache()


def _find_dir(filename: str):
    """Return the first system font directory containing filename, or None."""
    for root in pdf_fonts.default_font_roots():
        for path in root.rglob(filename):
            return path.parent
    return None


def _dejavu_dir():
    directory = _find_dir("DejaVuSans.ttf")
    if directory is None:
        pytest.skip("DejaVu Sans is not installed")
    return directory


def test_pick_family_rejects_font_without_greek():
    """A font family lacking Greek coverage must not be selected."""
    family, files = pick_font_family([REPORTLAB_FONTS])
    assert family == ""
    assert files == {}


def test_pick_family_finds_unicode_font_on_system():
    family, files = pick_font_family(pdf_fonts.default_font_roots())
    if not family:
        pytest.skip("no Unicode TrueType font installed")
    assert files["regular"].is_file()
    assert pdf_fonts._has_unicode_coverage(files["regular"])


def test_fallback_to_winansi_when_no_font_found(monkeypatch):
    """Without any Unicode font the WinAnsi standard fonts are used."""
    monkeypatch.setattr(pdf_fonts, "default_font_roots", lambda font_dir=None: [])
    result = register_pdf_fonts()
    assert result.is_fallback is True
    assert result.names == WINANSI_FALLBACK
    assert result["bold"] == "Helvetica-Bold"


def test_font_dir_env_var_is_searched(monkeypatch, tmp_path):
    monkeypatch.setenv("DRUPAL_NEWS_PDF_FONT_DIR", str(tmp_path))
    assert tmp_path in pdf_fonts.default_font_roots()


def test_explicit_fonts_register_ttf_family():
    directory = _dejavu_dir()
    result = register_pdf_fonts(
        {
            "fonts": {
                "regular": str(directory / "DejaVuSans.ttf"),
                "bold": str(directory / "DejaVuSans-Bold.ttf"),
            }
        },
        search_system=False,
    )
    assert result.is_fallback is False
    assert set(result.names) == set(FACES)
    # Faces without a file degrade to the nearest available face.
    assert result.names["italic"] == result.names["regular"]
    assert result.names["bold_italic"] == result.names["bold"]
    assert result.names["mono"] == result.names["regular"]
    # ReportLab resolves <b>/<i> through the registered family.
    assert tt2ps(result.names["regular"], True, False) == result.names["bold"]
    assert tt2ps(result.names["regular"], False, True) == result.names["italic"]
    assert pdfmetrics.getFont(result.names["regular"]).face.charToGlyph.get(ord("ά"))


def test_unreadable_explicit_font_is_ignored():
    result = register_pdf_fonts(
        {"fonts": {"regular": "/nonexistent/font.ttf"}}, search_system=False
    )
    assert result.is_fallback is True


def test_markdown_to_pdf_embeds_unicode_font(tmp_path):
    directory = _dejavu_dir()
    md_path = tmp_path / "summary.md"
    md_path.write_text(
        "# Τίτλος\n\nΆγιοι της ημέρας • κατὰ Μᾶρκον 11:22–26 «quia»\n",
        encoding="utf-8",
    )
    pdf_path = tmp_path / "summary.pdf"
    ok, error = markdown_to_pdf(
        md_path,
        pdf_path,
        title="Τεστ",
        font_config={"fonts": {"regular": str(directory / "DejaVuSans.ttf")}},
    )
    assert ok is True
    assert error is None
    data = pdf_path.read_bytes()
    assert b"/FontFile2" in data  # embedded TrueType
    assert b"/ToUnicode" in data  # Unicode mapping for text extraction


def test_markdown_to_pdf_keeps_codehilite_blocks(monkeypatch, tmp_path):
    """Fenced code wrapped by codehilite (Pygments) must still be rendered."""
    monkeypatch.setattr(pdf_fonts, "default_font_roots", lambda font_dir=None: [])
    monkeypatch.setattr(rl_config, "pageCompression", 0)
    md_path = tmp_path / "summary.md"
    md_path.write_text(
        "# Title\n\n```\ndrush cr --uri=https://example.gr\n```\n\n> quote\n",
        encoding="utf-8",
    )
    pdf_path = tmp_path / "summary.pdf"
    ok, error = markdown_to_pdf(md_path, pdf_path, title="Test")
    assert ok is True
    data = pdf_path.read_bytes()
    assert b"drush cr --uri=https://example.gr" in data
    assert b"quote" in data
