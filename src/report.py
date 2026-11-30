"""Forensic examination PDF report generation.

Builds a clean, readable, multi-section report with PyMuPDF (fitz).

Non-overclaiming wording is preserved throughout: measurements are
descriptive indicators, scope is NOT_DETERMINED, and examiner notes
are clearly separated, human-authored content — never machine output.
"""

from __future__ import annotations

import html
import io
import json
from typing import Any

import fitz

from src.config import APP_VERSION

REPORT_TITLE = "L-FDIE Forensic Examination Report"

NON_OVERCLAIMING_STATEMENT = (
    "This report presents descriptive measurements and experimental "
    "indicators only. Scope is NOT_DETERMINED. Nothing in this report "
    "establishes that a file is authentic, original, or manipulated; "
    "human examination and validation against representative data are "
    "required before any conclusion."
)


def _esc(value: Any) -> str:
    if value is None:
        return "—"
    return html.escape(str(value))


def _fmt(value: Any) -> str:
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, float):
        return f"{value:g}"
    return str(value)


def _kv_table(rows: list[tuple[str, Any]]) -> str:
    body = "".join(
        f"<tr><td class='k'>{_esc(label)}</td><td>{_esc(_fmt(value))}</td></tr>"
        for label, value in rows
        if value is not None
    )
    if not body:
        body = "<tr><td class='k'>—</td><td>Not available</td></tr>"
    return f"<table class='kv'>{body}</table>"


def _get(obj: Any, key: str, default: Any = None) -> Any:
    return obj.get(key, default) if isinstance(obj, dict) else default


def _section(title: str, inner: str) -> str:
    return f"<section><h2>{_esc(title)}</h2>{inner}</section>"


# ---------------------------------------------------------------------------
# Section builders
# ---------------------------------------------------------------------------

def _examination_section(examination: dict, record: dict) -> str:
    size_bytes = record.get("size_bytes")
    if size_bytes is None:
        size_bytes = examination.get("size_bytes")
    rows = [
        ("Examination ID", record.get("examination_id") or examination.get("examination_id")),
        ("UTC timestamp", record.get("timestamp_utc")),
        ("Software version", record.get("software_version") or APP_VERSION),
        ("Original filename", record.get("original_filename") or examination.get("filename")),
        ("SHA-256", record.get("sha256") or examination.get("sha256")),
        ("Size (bytes)", size_bytes),
        ("Detected format", record.get("detected_format")),
        ("File type", examination.get("file_type")),
        ("Format", examination.get("format")),
        ("Status", examination.get("status")),
        ("Scope", "NOT_DETERMINED"),
    ]
    return _section("Examination Identity & Reproducibility", _kv_table(rows))


def _parameters_section(record: dict) -> str:
    params = _get(record, "parameters", {}) or {}
    rows = [
        ("ELA quality", params.get("ela_quality")),
        ("Max PDF pages", params.get("max_pdf_pages")),
        ("Max image pixels", params.get("max_image_pixels")),
    ]
    return _section("Analysis Parameters", _kv_table(rows))


def _file_info_section(examination: dict, analysis: dict) -> str:
    image_info = _get(analysis, "image_info", {}) or {}
    rows = []
    if image_info:
        rows.extend([
            ("Detected format", image_info.get("detected_format")),
            ("Width (px)", image_info.get("width")),
            ("Height (px)", image_info.get("height")),
            ("Color mode", image_info.get("color_mode")),
            ("Bit depth", image_info.get("bit_depth")),
            ("Has alpha", image_info.get("has_alpha")),
            ("EXIF orientation", image_info.get("orientation")),
            ("ICC profile present", image_info.get("icc_profile_present")),
            ("ICC profile description", image_info.get("icc_profile_description")),
        ])
    if examination.get("file_type") == "document" or "total_pages" in analysis:
        rows.extend([
            ("Total pages", analysis.get("total_pages")),
            ("Pages analyzed", analysis.get("pages_analyzed")),
            ("Truncated", analysis.get("truncated")),
        ])
    if not rows:
        rows.append(("Details", "No additional file information available."))
    return _section("File Information", _kv_table(rows))


def _metadata_section(analysis: dict) -> str:
    metadata = _get(analysis, "metadata", {}) or {}
    rows: list[tuple[str, Any]] = []

    if _get(analysis, "image_info"):
        image_info = _get(analysis, "image_info", {})
        preferred_image_keys = [
            ("detected_format", "Detected format"),
            ("color_mode", "Color mode"),
            ("bit_depth", "Bit depth"),
        ]
        rows.extend((label, image_info.get(key)) for key, label in preferred_image_keys)

    # EXIF-style fields (images)
    exif_keys = [
        ("make", "Make"), ("model", "Model"), ("lens_model", "Lens model"),
        ("datetime_original", "Datetime original"), ("datetime_digitized", "Datetime digitized"),
        ("datetime", "Datetime"), ("software", "Software"),
        ("exposure_time", "Exposure time"), ("f_number", "F-number"),
        ("iso", "ISO"), ("focal_length", "Focal length"), ("flash", "Flash"),
        ("gps_present", "GPS present"), ("gps_coordinates", "GPS coordinates"),
        ("thumbnail_present", "Thumbnail present"), ("orientation", "Orientation"),
        ("jpeg_comment", "JPEG comment"), ("xmp_present", "XMP present"),
        ("iptc_present", "IPTC present"),
    ]
    for key, label in exif_keys:
        if key in metadata:
            rows.append((label, metadata.get(key)))

    # PNG text chunks
    png_text = _get(metadata, "png_text_chunks", {})
    if png_text:
        rows.append(("PNG text chunks", json.dumps(png_text, ensure_ascii=False)))

    # PDF fields
    pdf_keys = [
        ("title", "Title"), ("author", "Author"), ("subject", "Subject"),
        ("creator", "Creator"), ("producer", "Producer"),
        ("creation_date", "Creation date"), ("modification_date", "Modification date"),
        ("pdf_version", "PDF version"), ("page_count", "Page count"),
        ("is_encrypted", "Encrypted"), ("embedded_file_count", "Embedded files"),
        ("has_signatures", "Has signatures"),
    ]
    for key, label in pdf_keys:
        if key in metadata:
            rows.append((label, metadata.get(key)))

    embedded_fonts = _get(metadata, "embedded_fonts", [])
    if embedded_fonts:
        rows.append(("Embedded fonts", ", ".join(embedded_fonts)))

    table = _kv_table(rows)

    missing = _get(metadata, "missing_fields", [])
    if missing:
        table += (
            "<p><b>Missing fields</b> (absence is not evidence of manipulation): "
            + _esc(", ".join(missing)) + "</p>"
        )
    present = _get(metadata, "present_fields", [])
    if present:
        table += "<p><b>Present fields</b>: " + _esc(", ".join(present)) + "</p>"

    caveats = _get(metadata, "caveats", [])
    if caveats:
        table += _list_block("Metadata caveats", caveats)

    return _section("Metadata Examination", table)


def _measurements_section(analysis: dict) -> str:
    """Deterministic, reproducible measurements."""
    entropy = _get(analysis, "entropy", {}) or {}
    spatial = _get(analysis, "spatial", {}) or {}
    ela = _get(analysis, "ela", {}) or {}
    jpeg = _get(analysis, "jpeg_compression", {}) or {}

    rows: list[tuple[str, Any]] = [
        ("Entropy (bits)", entropy.get("entropy")),
        ("Edge density", entropy.get("edge_density")),
        ("Spatial variance (Laplacian)", spatial.get("spatial_variance")),
    ]

    if ela:
        rows.extend([
            ("ELA quality used", ela.get("quality")),
            ("ELA anomaly score", ela.get("anomaly_score")),
            ("ELA mean residual", ela.get("mean_residual")),
            ("ELA max residual", ela.get("max_residual")),
            ("ELA nonzero ratio", ela.get("nonzero_ratio")),
        ])

    jpeg_inner = _get(jpeg, "jpeg", {})
    quant_stats = _get(jpeg, "quantization_statistics", {})
    if jpeg_inner:
        rows.extend([
            ("JPEG estimated quality", jpeg_inner.get("estimated_quality")),
            ("JPEG quantization table count", jpeg_inner.get("quantization_table_count")),
            ("JPEG component count", jpeg_inner.get("component_count")),
            ("JPEG quantization min", quant_stats.get("minimum")),
            ("JPEG quantization max", quant_stats.get("maximum")),
            ("JPEG quantization mean", quant_stats.get("mean")),
        ])

    intro = (
        "<p class='muted'>Deterministic measurements reproducible from the "
        "identified file and recorded parameters. These are descriptive; "
        "they are not proof of authenticity or manipulation.</p>"
    )
    return _section("Deterministic Measurements", intro + _kv_table(rows))


def _jpeg_detail_section(analysis: dict) -> str:
    jpeg = _get(analysis, "jpeg_compression", None)
    if not jpeg:
        return ""
    jpeg_inner = _get(jpeg, "jpeg", {}) or {}
    components = _get(jpeg_inner, "components", []) or []
    rows = [("Component count", jpeg_inner.get("component_count"))]
    for component in components:
        rows.append((
            f"Component {component.get('component_id')}",
            f"h={component.get('horizontal_sampling')} v={component.get('vertical_sampling')}",
        ))
    note = _esc(jpeg.get("note", ""))
    return _section(
        "JPEG Characterization",
        _kv_table(rows) + (f"<p class='muted'>{note}</p>" if note else ""),
    )


def _pdf_consistency_section(analysis: dict) -> str:
    if "document_consistency" not in analysis:
        return ""
    consistency = _get(analysis, "document_consistency", {}) or {}
    review = _get(consistency, "review_candidates", []) or []
    intro = _kv_table([
        ("Total pages", analysis.get("total_pages")),
        ("Pages analyzed", analysis.get("pages_analyzed")),
        ("Truncated", analysis.get("truncated")),
        ("Review candidates (experimental)", ", ".join(str(p) for p in review) if review else "None"),
    ])
    intro += (
        "<p class='muted'>Page-level differences can reflect legitimate "
        "layout; review candidates are not proof of manipulation.</p>"
    )

    pages = _get(analysis, "pages", []) or []
    if pages:
        rows = "".join(
            "<tr>"
            f"<td>{_esc(p.get('page'))}</td>"
            f"<td>{_esc(_fmt(p.get('width')))}×{_esc(_fmt(p.get('height')))}</td>"
            f"<td>{_esc(p.get('text_char_count'))}</td>"
            f"<td>{_esc(p.get('embedded_image_count'))}</td>"
            f"<td>{_esc(p.get('font_count'))}</td>"
            f"<td>{_esc(_fmt((_get(p, 'entropy', {}) or {}).get('entropy')))}</td>"
            f"<td>{_esc(_fmt((_get(p, 'spatial', {}) or {}).get('spatial_variance')))}</td>"
            "</tr>"
            for p in pages
        )
        intro += (
            "<table class='grid'><thead><tr>"
            "<th>Page</th><th>Dimensions</th><th>Text chars</th><th>Images</th>"
            "<th>Fonts</th><th>Entropy</th><th>Spatial variance</th>"
            f"</tr></thead><tbody>{rows}</tbody></table>"
        )

    return _section("PDF Structural & Page Consistency", intro)


def _experimental_section(analysis: dict) -> str:
    evidence = _get(analysis, "evidence", {}) or {}
    rows = [
        ("Assessment", evidence.get("assessment", "NOT_DETERMINED")),
        ("Assessment scope", evidence.get("assessment_scope")),
        ("Validated trigger count", evidence.get("validated_trigger_count", 0)),
    ]
    experimental = _get(evidence, "experimental_indicators", {}) or {}
    html_out = _kv_table(rows)

    if experimental:
        items = "".join(
            f"<li><b>{_esc(name)}</b>: " + _esc(_fmt(value)) + "</li>"
            for name, value in experimental.items()
        )
        html_out += f"<ul>{items}</ul>"

    consistency = _get(analysis, "document_consistency", None)
    if consistency:
        candidates = _get(consistency, "review_candidates", []) or []
        html_out += (
            "<p><b>Experimental page-deviation review candidates</b> "
            "(not proof): " + (_esc(", ".join(str(p) for p in candidates)) if candidates else "None") + "</p>"
        )

    return _section("Experimental Indicators", html_out)


def _processor_status_section(record: dict) -> str:
    status = _get(record, "processor_status", {}) or {}
    rows = []
    for name, info in status.items():
        info = info or {}
        rows.append(
            f"<tr><td>{_esc(name)}</td><td>{_esc(info.get('status'))}</td>"
            f"<td>{_esc(_fmt(info.get('duration_ms')))} ms</td>"
            f"<td>{_esc(info.get('error')) if info.get('error') else '—'}</td></tr>"
        )
    table = (
        "<table class='grid'><thead><tr><th>Processor</th><th>Status</th>"
        "<th>Duration</th><th>Error</th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table>"
    )
    return _section("Processor Status", table)


def _list_block(title: str, items: list) -> str:
    if not items:
        return f"<p class='muted'>No {_esc(title.lower())} recorded.</p>"
    lis = "".join(f"<li>{_esc(item)}</li>" for item in items)
    return f"<h3>{_esc(title)}</h3><ul>{lis}</ul>"


def _limitations_section(examination: dict, analysis: dict) -> str:
    limitations = _get(examination, "limitations", []) or []
    engine_limits = (_get(analysis, "evidence", {}) or {}).get("limitations", []) or []
    combined = list(dict.fromkeys(list(limitations) + list(engine_limits)))
    body = _list_block("Limitations", combined)
    body += f"<p class='muted'>{_esc(NON_OVERCLAIMING_STATEMENT)}</p>"
    return _section("Limitations", body)


def _examiner_notes_section(examiner_notes: str) -> str:
    notes = examiner_notes.strip() if examiner_notes else ""
    body = (
        "<p class='muted'>Human-authored examiner notes. These are separate "
        "from machine-generated measurements and are not produced by the "
        "analysis pipeline.</p>"
    )
    if notes:
        # Preserve line breaks inside a bordered note box.
        safe = _esc(notes).replace("\n", "<br/>")
        body += f"<div class='notes'>{safe}</div>"
    else:
        body += "<div class='notes'><em>No examiner notes provided.</em></div>"
    return _section("Examiner Notes", body)


# ---------------------------------------------------------------------------
# HTML document
# ---------------------------------------------------------------------------

_CSS = """
body { font-family: sans-serif; color: #1f2a26; font-size: 10pt; }
h1 { font-size: 20pt; margin: 0 0 4pt 0; }
h2 { font-size: 13pt; border-bottom: 1px solid #c8bda6; padding-bottom: 3pt; margin-top: 18pt; }
h3 { font-size: 11pt; margin-bottom: 4pt; }
section { margin-bottom: 8pt; }
table { border-collapse: collapse; width: 100%; margin: 6pt 0; }
td, th { border: 1px solid #ded6c6; padding: 4pt 6pt; vertical-align: top; text-align: left; }
th { background: #f7f2e8; }
td.k { width: 38%; font-weight: bold; background: #faf7f0; }
.muted { color: #5a665f; font-size: 9pt; }
.notes { border: 1px solid #b23a1e; background: #f6e3da; padding: 8pt; margin-top: 6pt; }
ul { margin: 4pt 0 4pt 16pt; padding: 0; }
li { margin-bottom: 3pt; }
.subtitle { color: #5a665f; margin-top: 0; }
"""


def _unwrap_result(examination: dict) -> dict:
    """Unwrap a `/analyze` wrapper (`result` nested) into raw output.

    Top-level `filename`, `size_bytes`, `sha256` and `examination_id`
    are merged into the unwrapped dict cleanly. Raw `analyze_file`
    output is returned unchanged.
    """

    result = _get(examination, "result", None)
    if isinstance(result, dict):
        merged = dict(result)
        for key in ("filename", "size_bytes", "sha256", "examination_id"):
            value = examination.get(key)
            if value is not None:
                merged[key] = value
        return merged
    return examination


def build_examination_html(examination: dict, examiner_notes: str = "") -> str:
    examination = examination if isinstance(examination, dict) else {}
    examination = _unwrap_result(examination)
    analysis = _get(examination, "analysis", {}) or {}
    record = _get(examination, "examination_record", {}) or {}

    parts = [
        f"<h1>{_esc(REPORT_TITLE)}</h1>",
        f"<p class='subtitle'>{_esc(NON_OVERCLAIMING_STATEMENT)}</p>",
        _examination_section(examination, record),
        _parameters_section(record),
        _file_info_section(examination, analysis),
        _metadata_section(analysis),
        _measurements_section(analysis),
        _jpeg_detail_section(analysis),
        _pdf_consistency_section(analysis),
        _experimental_section(analysis),
        _processor_status_section(record),
        _limitations_section(examination, analysis),
        _examiner_notes_section(examiner_notes),
    ]

    return (
        "<html><head><meta charset='utf-8'><style>" + _CSS + "</style></head>"
        "<body>" + "".join(parts) + "</body></html>"
    )


def build_examination_pdf(examination: dict, examiner_notes: str = "") -> bytes:
    """Render the examination + examiner notes to a PDF (bytes, %PDF-...)."""
    html_doc = build_examination_html(examination, examiner_notes)

    story = fitz.Story(html_doc)
    buffer = io.BytesIO()
    writer = fitz.DocumentWriter(buffer)

    mediabox = fitz.paper_rect("a4")
    content_rect = mediabox + (42, 42, -42, -42)

    more = 1
    while more:
        device = writer.begin_page(mediabox)
        more, _ = story.place(content_rect)
        story.draw(device)
        writer.end_page()

    writer.close()
    return buffer.getvalue()
