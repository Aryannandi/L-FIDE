"""File identity and metadata extraction.

Everything here is read-only: source files are never modified.

Extracted metadata is self-reported by the file or its encoder.
Absence of a field, or presence of an editing-software tag, is
not evidence of manipulation. See `caveats` in the output.
"""

from __future__ import annotations
# MODULE LOG: src/processors/metadata.py — traced functions log ENTER/EXIT/ERROR via log_call(LOG).
from src.observability import get_logger, log_call

LOG = get_logger(__name__)

import logging

logger = logging.getLogger(__name__)


import hashlib
import io
import math
from fractions import Fraction
from typing import Any

import fitz
from PIL import ExifTags, Image, IptcImagePlugin

from src.config import MAX_IMAGE_PIXELS, MAX_PDF_PAGES

# Hard cap for Pillow decoding (decompression-bomb protection).
Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS

SHA256_CHUNK_SIZE = 64 * 1024  # 64 KB streaming chunks

PNG_TEXT_MAX_LENGTH = 2048  # truncate very long text-chunk values

# ---------------------------------------------------------------------------
# EXIF tag identifiers (numeric IDs are stable across Pillow versions)
# ---------------------------------------------------------------------------

EXIF_ORIENTATION = 274
EXIF_MAKE = 271
EXIF_MODEL = 272
EXIF_SOFTWARE = 305
EXIF_DATETIME = 306

EXIF_DATETIME_ORIGINAL = 36867
EXIF_DATETIME_DIGITIZED = 36868
EXIF_EXPOSURE_TIME = 33434
EXIF_F_NUMBER = 33437
EXIF_ISO = 34855
EXIF_FLASH = 37385
EXIF_FOCAL_LENGTH = 37386
EXIF_LENS_MODEL = 42036

GPS_LATITUDE_REF = 1
GPS_LATITUDE = 2
GPS_LONGITUDE_REF = 3
GPS_LONGITUDE = 4

try:  # Pillow >= 9.4 enums; fall back to raw IFD ids
    EXIF_IFD_ID = ExifTags.IFD.Exif
    GPS_IFD_ID = ExifTags.IFD.GPSInfo
    IFD1_ID = ExifTags.IFD.IFD1
except AttributeError:  # pragma: no cover - defensive for older Pillow
    EXIF_IFD_ID = 34665
    GPS_IFD_ID = 34853
    IFD1_ID = 1

EXIF_FIELDS = [
    "make",
    "model",
    "lens_model",
    "datetime_original",
    "datetime_digitized",
    "datetime",
    "software",
    "exposure_time",
    "f_number",
    "iso",
    "focal_length",
    "flash",
    "gps_present",
    "gps_coordinates",
    "thumbnail_present",
    "thumbnail_mismatch",
]

# Fields whose presence/absence is tracked in present_fields/missing_fields.
VALUE_FIELDS = [
    "make",
    "model",
    "lens_model",
    "datetime_original",
    "datetime_digitized",
    "datetime",
    "software",
    "exposure_time",
    "f_number",
    "iso",
    "focal_length",
    "flash",
    "gps_coordinates",
    "orientation",
    "icc_profile_description",
    "png_text_chunks",
    "jpeg_comment",
]

METADATA_CAVEATS = [
    "Absence of a metadata field does not prove manipulation; "
    "many tools strip, rewrite, or never embed metadata.",
    "Presence of an editing-software tag does not prove a file was "
    "altered; software tags only record what wrote or re-saved the file.",
    "Embedded timestamps do not guarantee timezone accuracy; they can "
    "be set, copied, or edited and are not proof of capture time.",
    "Metadata is self-reported by the file or encoder; it may be "
    "incomplete, inaccurate, or forged.",
    "Missing or unreadable fields are reported honestly as missing; "
    "this is a structural observation, not a forensic finding.",
]

PDF_METADATA_CAVEATS = [
    "Absence of PDF metadata does not prove manipulation; producers "
    "often omit or sanitize document information.",
    "Producer/creator strings are self-reported by the generating "
    "software and do not prove which tool actually made the document.",
    "Embedded timestamps do not guarantee timezone accuracy and may "
    "not reflect actual creation or modification time.",
    "Page structure, embedded files, fonts, and signatures describe "
    "the container; they are not proof of content authenticity.",
]


# ---------------------------------------------------------------------------
# SHA-256 identity
# ---------------------------------------------------------------------------

# TRACE: Compute sha256 — entry, exit, duration, and errors are logged.
@log_call(LOG)
def compute_sha256(file_path: str) -> str:
    """Return the lowercase hex SHA-256 of a file.

    Streams the file in 64 KB chunks and never modifies the original.
    """

    digest = hashlib.sha256()

    with open(file_path, "rb") as handle:
        while True:
            chunk = handle.read(SHA256_CHUNK_SIZE)
            if not chunk:
                break
            digest.update(chunk)

    return digest.hexdigest()


# ---------------------------------------------------------------------------
# JSON-safe conversion
# ---------------------------------------------------------------------------

# TRACE: Internal helper: json safe — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _json_safe(value: Any) -> Any:
    """Convert Pillow/pytest-style values into JSON-safe primitives."""

    if value is None:
        return None

    if isinstance(value, bool):
        return value

    if isinstance(value, int):
        return int(value)

    if isinstance(value, float):
        return float(value) if math.isfinite(value) else None

    # IFDRational subclasses fractions.Fraction in Pillow >= 9.4
    if isinstance(value, Fraction):
        try:
            as_float = float(value)
        except (ValueError, ZeroDivisionError, OverflowError):
            return None
        return as_float if math.isfinite(as_float) else None

    if isinstance(value, (bytes, bytearray, memoryview)):
        raw = bytes(value)
        raw = raw.rstrip(b"\x00")
        for encoding in ("utf-8", "latin-1"):
            try:
                return raw.decode(encoding).replace("\x00", "").strip()
            except UnicodeDecodeError:
                continue
        return raw.hex()

    if isinstance(value, str):
        return value.replace("\x00", "").rstrip("\x00").strip()

    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]

    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}

    # Last resort for exotic Pillow values
    try:
        return str(value)
    except Exception:  # pragma: no cover - defensive
        return None


# TRACE: Internal helper: rational to float — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _rational_to_float(value: Any) -> float | None:
    """Internal helper: rational to float. Logs entry, exit, duration, and errors."""
    safe = _json_safe(value)
    if safe is None or isinstance(safe, bool):
        return None
    if isinstance(safe, (int, float)):
        return float(safe) if math.isfinite(float(safe)) else None
    if isinstance(safe, (list, tuple)) and len(safe) >= 2:
        try:
            num = float(safe[0])
            den = float(safe[1])
            if den == 0:
                return None
            result = num / den
            return result if math.isfinite(result) else None
        except (ValueError, TypeError, ZeroDivisionError):
            return None
    return None


# TRACE: Internal helper: clean str — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _clean_str(value: Any) -> str | None:
    """Internal helper: clean str. Logs entry, exit, duration, and errors."""
    safe = _json_safe(value)
    if safe is None:
        return None
    if isinstance(safe, str):
        stripped = safe.strip()
        return stripped or None
    if isinstance(safe, (int, float, bool)):
        return str(safe)
    return None


# ---------------------------------------------------------------------------
# EXIF extraction
# ---------------------------------------------------------------------------

# TRACE: Internal helper: get exif — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _get_exif(image: Image.Image) -> Any:
    """Internal helper: get exif. Logs entry, exit, duration, and errors."""
    try:
        exif = image.getexif()
    except Exception:
        return None
    if not exif:
        return None
    return exif


# TRACE: Internal helper: exif ifd — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _exif_ifd(exif: Any, ifd_id: Any) -> dict:
    """Internal helper: exif ifd. Logs entry, exit, duration, and errors."""
    if exif is None:
        return {}
    try:
        result = exif.get_ifd(ifd_id)
    except Exception:
        return {}
    return dict(result) if result else {}


# TRACE: Internal helper: gps to decimal — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _gps_to_decimal(values: Any, ref: Any) -> float | None:
    """Internal helper: gps to decimal. Logs entry, exit, duration, and errors."""
    try:
        parts = [_rational_to_float(v) for v in list(values)]
    except (TypeError, ValueError):
        return None
    if not parts or parts[0] is None:
        return None
    degrees = parts[0] or 0.0
    minutes = parts[1] if len(parts) > 1 and parts[1] is not None else 0.0
    seconds = parts[2] if len(parts) > 2 and parts[2] is not None else 0.0
    decimal = degrees + minutes / 60.0 + seconds / 3600.0
    ref_str = _clean_str(ref)
    if ref_str and ref_str.upper() in ("S", "W"):
        decimal = -decimal
    return decimal if math.isfinite(decimal) else None


# TRACE: Internal helper: extract exif fields — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _extract_exif_fields(image: Image.Image) -> dict:
    """Internal helper: extract exif fields. Logs entry, exit, duration, and errors."""
    result: dict[str, Any] = {field: None for field in EXIF_FIELDS}
    result["gps_present"] = False
    result["thumbnail_present"] = False

    exif = _get_exif(image)
    if exif is None:
        return result

    xifd = _exif_ifd(exif, EXIF_IFD_ID)
    gps = _exif_ifd(exif, GPS_IFD_ID)
    ifd1 = _exif_ifd(exif, IFD1_ID)

    # --- base IFD0 ---
    result["make"] = _clean_str(exif.get(EXIF_MAKE))
    result["model"] = _clean_str(exif.get(EXIF_MODEL))
    result["software"] = _clean_str(exif.get(EXIF_SOFTWARE))
    result["datetime"] = _clean_str(exif.get(EXIF_DATETIME))

    # --- EXIF sub-IFD ---
    result["lens_model"] = _clean_str(xifd.get(EXIF_LENS_MODEL))
    result["datetime_original"] = _clean_str(xifd.get(EXIF_DATETIME_ORIGINAL))
    result["datetime_digitized"] = _clean_str(xifd.get(EXIF_DATETIME_DIGITIZED))
    result["exposure_time"] = _rational_to_float(xifd.get(EXIF_EXPOSURE_TIME))
    result["f_number"] = _rational_to_float(xifd.get(EXIF_F_NUMBER))
    result["focal_length"] = _rational_to_float(xifd.get(EXIF_FOCAL_LENGTH))

    iso_value = _json_safe(xifd.get(EXIF_ISO))
    if isinstance(iso_value, list) and len(iso_value) == 1:
        iso_value = iso_value[0]
    if isinstance(iso_value, (int, float)) and not isinstance(iso_value, bool):
        result["iso"] = int(iso_value)
    else:
        result["iso"] = iso_value

    flash_value = _json_safe(xifd.get(EXIF_FLASH))
    if isinstance(flash_value, (int, float)) and not isinstance(flash_value, bool):
        result["flash"] = int(flash_value)
    else:
        result["flash"] = flash_value

    # --- GPS sub-IFD ---
    result["gps_present"] = bool(gps)
    if gps:
        latitude = _gps_to_decimal(gps.get(GPS_LATITUDE), gps.get(GPS_LATITUDE_REF))
        longitude = _gps_to_decimal(gps.get(GPS_LONGITUDE), gps.get(GPS_LONGITUDE_REF))
        coordinates: dict[str, Any] = {}
        if latitude is not None:
            coordinates["latitude"] = latitude
            ref = _clean_str(gps.get(GPS_LATITUDE_REF))
            if ref:
                coordinates["latitude_ref"] = ref
        if longitude is not None:
            coordinates["longitude"] = longitude
            ref = _clean_str(gps.get(GPS_LONGITUDE_REF))
            if ref:
                coordinates["longitude_ref"] = ref
        if coordinates:
            # Also expose raw GPS values in JSON-safe form.
            coordinates["raw"] = _json_safe(gps)
            result["gps_coordinates"] = coordinates

    # --- thumbnail (IFD1) ---
    result["thumbnail_present"] = bool(ifd1)
    if not ifd1:
        result["thumbnail_present"] = bool(getattr(exif, "thumbnail", None))
    result["thumbnail_mismatch"] = _check_thumbnail_mismatch(image, exif)

    return result


# TRACE: Internal helper: check thumbnail mismatch — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _check_thumbnail_mismatch(image: Image.Image, exif: Any) -> dict[str, Any]:
    """Compare embedded EXIF thumbnail against the main image (read-only).

    Checks aspect ratio consistency and 32x32 grayscale Pearson correlation.
    Never modifies the original file.
    """
    thumb_bytes = None
    get_thumb = getattr(exif, "get_thumbnail", None)
    if callable(get_thumb):
        try:
            thumb_bytes = get_thumb()
        except Exception:  # noqa: BLE001
            thumb_bytes = None
    if not thumb_bytes:
        raw_thumb = getattr(exif, "thumbnail", None)
        if isinstance(raw_thumb, (bytes, bytearray)):
            thumb_bytes = bytes(raw_thumb)

    if not thumb_bytes:
        return {
            "checked": False,
            "mismatch_detected": False,
            "reason": "no_thumbnail",
        }

    try:
        with Image.open(io.BytesIO(thumb_bytes)) as thumb_img:
            thumb_w, thumb_h = thumb_img.size
            main_w, main_h = image.size
            if thumb_w <= 0 or thumb_h <= 0 or main_w <= 0 or main_h <= 0:
                return {
                    "checked": False,
                    "mismatch_detected": False,
                    "reason": "invalid_dimensions",
                }

            main_ar = main_w / main_h
            thumb_ar = thumb_w / thumb_h
            ar_diff = abs(main_ar - thumb_ar) / max(main_ar, thumb_ar)
            # Also allow 90-degree rotated thumbnail/main aspect ratio
            swapped_ar = thumb_h / thumb_w
            swapped_ar_diff = abs(main_ar - swapped_ar) / max(main_ar, swapped_ar)
            effective_ar_diff = min(ar_diff, swapped_ar_diff)

            # 32x32 grayscale Pearson correlation
            import numpy as np

            main_small = np.asarray(
                image.convert("L").resize((32, 32)), dtype=np.float32
            ).ravel()
            thumb_small = np.asarray(
                thumb_img.convert("L").resize((32, 32)), dtype=np.float32
            ).ravel()

            main_centered = main_small - np.mean(main_small)
            thumb_centered = thumb_small - np.mean(thumb_small)
            denom = float(np.linalg.norm(main_centered) * np.linalg.norm(thumb_centered))
            if denom > 1e-6:
                corr = float(np.dot(main_centered, thumb_centered) / denom)
            else:
                corr = 1.0 if np.allclose(main_small, thumb_small) else 0.0

            ar_mismatch = effective_ar_diff > 0.15
            visual_mismatch = corr < 0.50
            mismatch_detected = bool(ar_mismatch or visual_mismatch)

            reason = None
            if ar_mismatch and visual_mismatch:
                reason = "aspect_ratio_and_visual_mismatch"
            elif ar_mismatch:
                reason = "aspect_ratio_mismatch"
            elif visual_mismatch:
                reason = "visual_content_mismatch"

            return {
                "checked": True,
                "mismatch_detected": mismatch_detected,
                "aspect_ratio_diff": round(float(effective_ar_diff), 4),
                "visual_correlation": round(float(corr), 4),
                "main_size": [int(main_w), int(main_h)],
                "thumbnail_size": [int(thumb_w), int(thumb_h)],
                "reason": reason,
            }
    except Exception:  # noqa: BLE001
        return {
            "checked": False,
            "mismatch_detected": False,
            "reason": "unreadable_thumbnail",
        }


# ---------------------------------------------------------------------------
# ICC profile description
# ---------------------------------------------------------------------------

# TRACE: Internal helper: parse icc desc tag — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _parse_icc_desc_tag(data: bytes) -> str | None:
    """Internal helper: parse icc desc tag. Logs entry, exit, duration, and errors."""
    try:
        if len(data) < 12:
            return None
        tag_type = data[0:4]
        if tag_type == b"desc":
            length = int.from_bytes(data[8:12], "big")
            text = data[12:12 + max(0, length - 1)]
            return text.split(b"\x00", 1)[0].decode("latin-1").strip() or None
        if tag_type == b"mluc":
            record_count = int.from_bytes(data[8:12], "big")
            # record size at 12:16; records start at offset 16
            record_size = int.from_bytes(data[12:16], "big") or 12
            for index in range(record_count):
                base = 16 + index * record_size
                str_len = int.from_bytes(data[base + 4:base + 8], "big")
                str_off = int.from_bytes(data[base + 8:base + 12], "big")
                raw = data[str_off:str_off + str_len]
                try:
                    return raw.decode("utf-16-be").strip("\x00").strip() or None
                except UnicodeDecodeError:
                    continue
        if tag_type == b"text":
            return data[8:].split(b"\x00", 1)[0].decode("latin-1").strip() or None
    except Exception:
        return None
    return None


# TRACE: Internal helper: icc profile description — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _icc_profile_description(profile: bytes) -> str | None:
    # 1) minimal ICC tag-table scan for the `desc` tag
    """Internal helper: icc profile description. Logs entry, exit, duration, and errors."""
    try:
        if len(profile) >= 132:
            count = int.from_bytes(profile[128:132], "big")
            offset = 132
            for _ in range(count):
                signature = profile[offset:offset + 4]
                tag_off = int.from_bytes(profile[offset + 4:offset + 8], "big")
                tag_size = int.from_bytes(profile[offset + 8:offset + 12], "big")
                if signature == b"desc":
                    description = _parse_icc_desc_tag(profile[tag_off:tag_off + tag_size])
                    if description:
                        return description
                offset += 12
    except Exception:
        pass

    # 2) Pillow ImageCms fallback
    try:
        from PIL import ImageCms

        cms_profile = ImageCms.ImageCmsProfile(io.BytesIO(profile))
        description = getattr(cms_profile.profile, "profile_description", None)
        if description:
            return str(description).strip() or None
    except Exception:
        pass

    return None


# ---------------------------------------------------------------------------
# PNG / JPEG / XMP / IPTC extras
# ---------------------------------------------------------------------------

_PNG_NON_TEXT_KEYS = {
    "dpi", "gamma", "icc_profile", "transparency", "exif", "photoshop",
    "iptc", "xml:com.adobe.xmp", "xmp", "srgb", "bits",
    "interlace", "aspect", "chromaticity", "background", "time",
}


# TRACE: Internal helper: png text chunks — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _png_text_chunks(image: Image.Image) -> dict:
    """Internal helper: png text chunks. Logs entry, exit, duration, and errors."""
    source: dict = {}
    text_attr = getattr(image, "text", None)
    if isinstance(text_attr, dict) and text_attr:
        source = dict(text_attr)
    else:
        for key, value in (image.info or {}).items():
            if isinstance(key, str) and key.lower() not in _PNG_NON_TEXT_KEYS:
                source[key] = value

    chunks: dict[str, Any] = {}
    for key, value in source.items():
        safe = _json_safe(value)
        if isinstance(safe, str) and len(safe) > PNG_TEXT_MAX_LENGTH:
            safe = safe[:PNG_TEXT_MAX_LENGTH] + "…[truncated]"
        elif safe is not None and not isinstance(safe, str):
            safe = str(safe)
            if len(safe) > PNG_TEXT_MAX_LENGTH:
                safe = safe[:PNG_TEXT_MAX_LENGTH] + "…[truncated]"
        chunks[str(key)] = safe
    return chunks


# TRACE: Internal helper: jpeg comment — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _jpeg_comment(image: Image.Image) -> str | None:
    """Internal helper: jpeg comment. Logs entry, exit, duration, and errors."""
    comment = (image.info or {}).get("comment")
    if comment is None:
        return None
    cleaned = _clean_str(comment)
    return cleaned


# TRACE: Internal helper: xmp present — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _xmp_present(image: Image.Image) -> bool:
    """Internal helper: xmp present. Logs entry, exit, duration, and errors."""
    for key in (image.info or {}):
        lowered = str(key).lower()
        if lowered in ("xml:com.adobe.xmp", "xmp", "xmp-xml", "adobe-xmp"):
            value = image.info.get(key)
            if value:
                return True
    return False


# TRACE: Internal helper: iptc present — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _iptc_present(image: Image.Image) -> bool:
    """Internal helper: iptc present. Logs entry, exit, duration, and errors."""
    try:
        info = IptcImagePlugin.getiptcinfo(image)
        if info:
            return True
    except Exception:
        pass
    for key in ("iptc", "photoshop"):
        if (image.info or {}).get(key):
            return True
    return False


# ---------------------------------------------------------------------------
# Raw tag / XMP dumps
# ---------------------------------------------------------------------------

RAW_TAG_MAX_LENGTH = 1024
XMP_RAW_MAX_LENGTH = 16384
_XMP_INFO_KEYS = {"xml:com.adobe.xmp", "xmp", "xmp-xml", "adobe-xmp"}


# TRACE: Internal helper: raw tag value — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _raw_tag_value(value: Any) -> Any:
    """Convert a raw tag value to JSON-safe form, truncating large payloads."""

    if isinstance(value, (bytes, bytearray, memoryview)):
        raw = bytes(value)
        if len(raw) > 256:
            return f"<{len(raw)} bytes>"
        value = raw

    safe = _json_safe(value)
    if isinstance(safe, str) and len(safe) > RAW_TAG_MAX_LENGTH:
        return safe[:RAW_TAG_MAX_LENGTH] + "…[truncated]"
    return safe


# TRACE: Internal helper: named raw tags — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _named_raw_tags(mapping: dict, tag_names: dict) -> dict:
    """Map numeric tag IDs to human-readable names for a raw tag dump."""

    named: dict[str, Any] = {}
    for tag_id, value in mapping.items():
        try:
            name = tag_names.get(tag_id)
        except Exception:
            name = None
        if not name:
            name = str(tag_id)
        named[str(name)] = _raw_tag_value(value)
    return named


# TRACE: Internal helper: raw metadata tags — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _raw_metadata_tags(image: Image.Image) -> dict:
    """Summarize all available raw EXIF (IFD0/EXIF/GPS/IFD1) and PNG info tags."""

    groups: dict[str, dict] = {}

    exif = _get_exif(image)
    if exif is not None:
        try:
            base_ifd = {tag: exif.get(tag) for tag in exif}
        except Exception:
            base_ifd = {}
        if base_ifd:
            groups["exif_ifd0"] = _named_raw_tags(base_ifd, ExifTags.TAGS)

        for group_key, ifd_id, names in (
            ("exif", EXIF_IFD_ID, ExifTags.TAGS),
            ("gps", GPS_IFD_ID, ExifTags.GPSTAGS),
            ("ifd1", IFD1_ID, ExifTags.TAGS),
        ):
            ifd = _exif_ifd(exif, ifd_id)
            if ifd:
                groups[group_key] = _named_raw_tags(ifd, names)

    if image.format == "PNG":
        png_info: dict[str, Any] = {}
        for key, value in (image.info or {}).items():
            if key in ("icc_profile", "exif", "transparency"):
                # Binary blobs are summarized elsewhere or not tag-like.
                continue
            png_info[str(key)] = _raw_tag_value(value)
        if png_info:
            groups["png_info"] = png_info

    return groups


# TRACE: Internal helper: xmp raw — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _xmp_raw(image: Image.Image) -> str | None:
    """Return the raw XMP packet when the file carries one."""

    for key in (image.info or {}):
        if str(key).lower() not in _XMP_INFO_KEYS:
            continue
        safe = _json_safe((image.info or {}).get(key))
        if safe is None:
            continue
        if not isinstance(safe, str):
            safe = str(safe)
        safe = safe.strip()
        if not safe:
            continue
        if len(safe) > XMP_RAW_MAX_LENGTH:
            return safe[:XMP_RAW_MAX_LENGTH] + "…[truncated]"
        return safe
    return None


# ---------------------------------------------------------------------------
# image_info
# ---------------------------------------------------------------------------

_MODE_BIT_DEPTH = {
    "1": 1, "L": 8, "P": 8, "PA": 8, "LA": 8,
    "RGB": 8, "RGBA": 8, "RGBa": 8, "RGBX": 8, "CMYK": 8,
    "YCbCr": 8, "LAB": 8, "HSV": 8,
    "I": 32, "F": 32, "I;16": 16, "I;16B": 16, "I;16L": 16, "I;16N": 16,
}


# TRACE: Internal helper: bit depth — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _bit_depth(image: Image.Image) -> int:
    """Internal helper: bit depth. Logs entry, exit, duration, and errors."""
    info_bits = (image.info or {}).get("bitdepth") or (image.info or {}).get("bits")
    if isinstance(info_bits, int) and info_bits > 0:
        return info_bits
    bits = getattr(image, "bits", None)
    if isinstance(bits, int) and bits > 0:
        return bits
    return _MODE_BIT_DEPTH.get(image.mode, 8)


# TRACE: Internal helper: has alpha — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _has_alpha(image: Image.Image) -> bool:
    """Internal helper: has alpha. Logs entry, exit, duration, and errors."""
    if image.mode in ("RGBA", "LA", "PA", "RGBa"):
        return True
    if image.mode == "P" and "transparency" in (image.info or {}):
        return True
    if image.mode.endswith("A"):
        return True
    return False


# TRACE: Internal helper: build image info — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _build_image_info(image: Image.Image) -> dict:
    """Internal helper: build image info. Logs entry, exit, duration, and errors."""
    width, height = image.size
    exif = _get_exif(image)
    orientation = None
    if exif is not None:
        raw_orientation = _json_safe(exif.get(EXIF_ORIENTATION))
        if isinstance(raw_orientation, (int, float)) and not isinstance(raw_orientation, bool):
            orientation = int(raw_orientation)

    icc_profile = (image.info or {}).get("icc_profile")
    icc_present = bool(icc_profile)
    icc_description = _icc_profile_description(bytes(icc_profile)) if icc_present else None

    return {
        "detected_format": image.format,
        "width": int(width),
        "height": int(height),
        "color_mode": image.mode,
        "bit_depth": _bit_depth(image),
        "has_alpha": _has_alpha(image),
        "orientation": orientation,
        "icc_profile_present": icc_present,
        "icc_profile_description": icc_description,
    }


# ---------------------------------------------------------------------------
# Public: image metadata
# ---------------------------------------------------------------------------

# TRACE: Extract image metadata — entry, exit, duration, and errors are logged.
@log_call(LOG)
def extract_image_metadata(image_path: str) -> dict:
    """Extract identity + embedded metadata from an image.

    Returns a JSON-serializable dict. Never modifies the source file.
    """

    Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS

    with Image.open(image_path) as image:
        # Force header parsing; tolerate truncated pixel data.
        image.load()

        image_info = _build_image_info(image)
        exif_fields = _extract_exif_fields(image)

        detected_format = image.format
        png_text_chunks = _png_text_chunks(image) if detected_format == "PNG" else {}
        jpeg_comment = _jpeg_comment(image) if detected_format == "JPEG" else None
        xmp_present = _xmp_present(image)
        iptc_present = _iptc_present(image)
        raw_tags = _raw_metadata_tags(image)
        xmp_raw = _xmp_raw(image)

    result: dict[str, Any] = {
        "image_info": image_info,
        # EXIF (safe-converted to JSON primitives)
        **{field: exif_fields.get(field) for field in EXIF_FIELDS},
        "orientation": image_info.get("orientation"),
        # format-specific extras
        "png_text_chunks": png_text_chunks,
        "jpeg_comment": jpeg_comment,
        "xmp_present": xmp_present,
        "iptc_present": iptc_present,
        # complete raw dumps of embedded tags / XMP packet
        "raw_tags": raw_tags,
        "xmp_raw": xmp_raw,
    }

    present = [
        field for field in VALUE_FIELDS
        if _field_present(result.get(field))
    ]
    missing = [field for field in VALUE_FIELDS if field not in present]

    # `gps_coordinates` is only included when actually present.
    if not _field_present(result.get("gps_coordinates")):
        result.pop("gps_coordinates", None)

    result["present_fields"] = sorted(present)
    result["missing_fields"] = sorted(missing)
    result["caveats"] = list(METADATA_CAVEATS)

    return _json_safe(result)


# TRACE: Internal helper: field present — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _field_present(value: Any) -> bool:
    """Internal helper: field present. Logs entry, exit, duration, and errors."""
    if value is None:
        return False
    if value is False:
        return False
    if isinstance(value, str) and not value.strip():
        return False
    if isinstance(value, (list, dict)) and len(value) == 0:
        return False
    return True


# ---------------------------------------------------------------------------
# Public: PDF metadata
# ---------------------------------------------------------------------------

# TRACE: Internal helper: pdf version — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _pdf_version(document: Any, path: str) -> str | None:
    """Internal helper: pdf version. Logs entry, exit, duration, and errors."""
    metadata = document.metadata or {}
    fmt = metadata.get("format")
    if fmt:
        return str(fmt)
    # xref-style header scan: %PDF-1.x
    try:
        with open(path, "rb") as handle:
            head = handle.read(1024)
        marker = head.find(b"%PDF-")
        if marker != -1:
            tail = head[marker + 5:marker + 12]
            version = tail.split()[0].split(b"\n")[0].split(b"\r")[0]
            return "PDF " + version.decode("latin-1", "replace")
    except OSError:
        pass
    return None


# TRACE: Extract pdf metadata — entry, exit, duration, and errors are logged.
@log_call(LOG)
def extract_pdf_metadata(pdf_path: str) -> dict:
    """Extract PDF document metadata and structural facts with fitz."""

    document = fitz.open(pdf_path)
    try:
        metadata = document.metadata or {}

        try:
            is_encrypted = bool(document.is_encrypted)
        except Exception:
            is_encrypted = False

        try:
            page_count = len(document)
        except Exception:
            page_count = 0

        try:
            embedded_file_count = int(document.embfile_count())
        except Exception:
            embedded_file_count = 0

        has_signatures = False
        embedded_fonts: set[str] = set()

        signature_type = int(getattr(fitz, "PDF_WIDGET_TYPE_SIGNATURE", 6))
        pages_inspected = min(page_count, MAX_PDF_PAGES)

        for page_index in range(pages_inspected):
            try:
                page = document.load_page(page_index)
            except Exception:
                continue

            # --- signature widgets ---
            try:
                widgets = page.widgets() or []
            except Exception:
                widgets = []
            for widget in widgets:
                try:
                    field_type = int(getattr(widget, "field_type", -1))
                except Exception:
                    field_type = -1
                field_type_string = str(getattr(widget, "field_type_string", "") or "")
                if field_type == signature_type or field_type_string.lower() == "signature":
                    has_signatures = True

            # --- embedded fonts ---
            try:
                fonts = page.get_fonts(full=True) or []
            except Exception:
                fonts = []
            for font in fonts:
                name = None
                try:
                    if len(font) >= 5:
                        name = font[3] or font[4]
                except Exception:
                    name = None
                if name:
                    embedded_fonts.add(str(name))

        # cheap document-level signature sweep for robustness
        if not has_signatures:
            try:
                has_signatures = _scan_for_signature_fields(document)
            except Exception:
                pass

        return _json_safe({
            "title": metadata.get("title") or None,
            "author": metadata.get("author") or None,
            "subject": metadata.get("subject") or None,
            "creator": metadata.get("creator") or None,
            "producer": metadata.get("producer") or None,
            "creation_date": metadata.get("creationDate") or None,
            "modification_date": metadata.get("modDate") or None,
            "pdf_version": _pdf_version(document, pdf_path),
            "page_count": page_count,
            "is_encrypted": is_encrypted,
            "embedded_file_count": embedded_file_count,
            "has_signatures": has_signatures,
            "embedded_fonts": sorted(embedded_fonts)[:50],
            "caveats": list(PDF_METADATA_CAVEATS),
        })
    finally:
        document.close()


# TRACE: Internal helper: scan for signature fields — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _scan_for_signature_fields(document: Any) -> bool:
    """Document-level fallback scan for signature fields (widget type 6)."""
    try:
        xref_length = document.xref_length()
    except Exception:
        return False
    for xref in range(1, xref_length):
        try:
            kind = document.xref_get_key(xref, "FT")
        except Exception:
            continue
        if kind and kind[1] in ("/Sig", "Sig"):
            return True
    return False
