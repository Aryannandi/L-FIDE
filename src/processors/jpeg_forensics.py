# MODULE LOG: src/processors/jpeg_forensics.py — traced functions log ENTER/EXIT/ERROR via log_call(LOG).
from src.observability import get_logger, log_call

LOG = get_logger(__name__)

import logging

logger = logging.getLogger(__name__)

from pathlib import Path

from PIL import Image


# TRACE: Internal helper: estimate quality from quantization — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _estimate_quality_from_quantization(
    quantization_table: list[int],
) -> int | None:
    """
    Estimate JPEG quality from the luminance quantization table.

    This is only an estimate because JPEG encoders can use
    custom quantization tables.
    """

    standard_luminance_table = [
        16, 11, 10, 16, 24, 40, 51, 61,
        12, 12, 14, 19, 26, 58, 60, 55,
        14, 13, 16, 24, 40, 57, 69, 56,
        14, 17, 22, 29, 51, 87, 80, 62,
        18, 22, 37, 56, 68, 109, 103, 77,
        24, 35, 55, 64, 81, 104, 113, 92,
        49, 64, 78, 87, 103, 121, 120, 101,
        72, 92, 95, 98, 112, 100, 103, 99,
    ]

    if len(quantization_table) != 64:
        return None

    # Compare against common JPEG quality scaling.
    best_quality = None
    best_error = float("inf")

    for quality in range(1, 101):

        if quality < 50:
            scale = 5000 / quality
        else:
            scale = 200 - quality * 2

        expected = [
            max(
                1,
                min(
                    255,
                    int(
                        (value * scale + 50)
                        // 100
                    ),
                ),
            )
            for value in standard_luminance_table
        ]

        error = sum(
            abs(a - b)
            for a, b in zip(
                quantization_table,
                expected,
            )
        )

        if error < best_error:
            best_error = error
            best_quality = quality

    return best_quality


# TRACE: Analyze jpeg compression — entry, exit, duration, and errors are logged.
@log_call(LOG)
def analyze_jpeg_compression(
    image_path: str,
) -> dict:
    """
    Characterize JPEG compression properties.

    This processor intentionally does NOT declare suspicious
    regions or manipulation.

    The output describes JPEG encoding characteristics that
    can later be combined with validated forensic signals.
    """

    path = Path(image_path)

    if not path.exists():
        raise FileNotFoundError(
            f"JPEG file not found: {image_path}"
        )

    # ---------------------------------------------------------
    # Open JPEG. The context manager guarantees the file handle
    # is always closed cleanly (no ResourceWarning: unclosed file).
    # ---------------------------------------------------------

    with Image.open(path) as image:

        # -----------------------------------------------------
        # Open JPEG
        # -----------------------------------------------------

        if image.format != "JPEG":
            raise ValueError(
                "JPEG forensic analysis requires a JPEG file"
            )

        # -----------------------------------------------------
        # Basic image information
        # -----------------------------------------------------

        width, height = image.size

        mode = image.mode

        # -----------------------------------------------------
        # JPEG quantization tables
        # -----------------------------------------------------

        quantization_tables = image.quantization

        if not quantization_tables:
            raise ValueError(
                "JPEG quantization tables are unavailable"
            )

        formatted_tables = {}

        for table_id, table_values in quantization_tables.items():

            formatted_tables[str(table_id)] = [
                int(value)
                for value in table_values
            ]

        # -----------------------------------------------------
        # Luminance table
        # -----------------------------------------------------

        luminance_table = quantization_tables.get(0)

        if luminance_table is None:
            luminance_table = next(
                iter(quantization_tables.values())
            )

        luminance_table = [
            int(value)
            for value in luminance_table
        ]

        estimated_quality = (
            _estimate_quality_from_quantization(
                luminance_table
            )
        )

        # -----------------------------------------------------
        # JPEG component information
        # -----------------------------------------------------

        component_info = []

        try:
            layer = image.layer

            if layer:
                for component in layer:

                    if len(component) >= 3:

                        component_id = component[0]
                        horizontal_sampling = component[1]
                        vertical_sampling = component[2]

                        component_info.append({
                            "component_id": int(
                                component_id
                            ),
                            "horizontal_sampling": int(
                                horizontal_sampling
                            ),
                            "vertical_sampling": int(
                                vertical_sampling
                            ),
                        })

        except AttributeError:
            component_info = []

    # ---------------------------------------------------------
    # File size
    # ---------------------------------------------------------

    file_size_bytes = path.stat().st_size

    # ---------------------------------------------------------
    # Compression statistics
    # ---------------------------------------------------------

    all_quantization_values = [
        value
        for table in formatted_tables.values()
        for value in table
    ]

    min_quantization = min(
        all_quantization_values
    )

    max_quantization = max(
        all_quantization_values
    )

    mean_quantization = (
        sum(all_quantization_values)
        / len(all_quantization_values)
    )

    # ---------------------------------------------------------
    # Result
    # ---------------------------------------------------------

    return {
        "method": "jpeg_compression_characterization",

        "image": {
            "width": width,
            "height": height,
            "mode": mode,
        },

        "file": {
            "size_bytes": file_size_bytes,
        },

        "jpeg": {
            "quantization_table_count": len(
                quantization_tables
            ),
            "quantization_tables": formatted_tables,
            "estimated_quality": estimated_quality,
            "component_count": len(
                component_info
            ),
            "components": component_info,
        },

        "quantization_statistics": {
            "minimum": min_quantization,
            "maximum": max_quantization,
            "mean": round(
                mean_quantization,
                4,
            ),
        },

        "candidate_region_count": 0,
        "candidate_regions": [],

        "requires_examination": False,

        "note": (
            "JPEG compression characterization only. "
            "These measurements do not prove manipulation "
            "and do not identify forged regions."
        ),
    }
