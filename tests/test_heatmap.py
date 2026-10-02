from pathlib import Path

import cv2

from src.processors.localization import analyze_tiles
from src.processors.heatmap import (
    create_deviation_map,
    draw_top_regions,
)


IMAGE_PATH = Path("tests/inputs/test.jpg")
OUTPUT_DIR = Path("tests/outputs")


def test_heatmap():

    if not IMAGE_PATH.exists():
        print(f"Image not found: {IMAGE_PATH}")
        return

    image = cv2.imread(str(IMAGE_PATH))

    if image is None:
        print("Unable to read image")
        return

    # Run tile localization
    localization = analyze_tiles(image)

    # Create output directory
    OUTPUT_DIR.mkdir(
        parents=True,
        exist_ok=True,
    )

    # ---------------------------------------------------------
    # Deviation Map
    # ---------------------------------------------------------

    deviation_map = create_deviation_map(
        image,
        localization["all_tiles"],
    )

    heatmap_path = (
        OUTPUT_DIR / "deviation_map.jpg"
    )

    cv2.imwrite(
        str(heatmap_path),
        deviation_map,
    )

    # ---------------------------------------------------------
    # Top Region Visualization
    # ---------------------------------------------------------

    top_regions = draw_top_regions(
        image,
        localization["top_tiles"],
    )

    regions_path = (
        OUTPUT_DIR / "top_regions.jpg"
    )

    cv2.imwrite(
        str(regions_path),
        top_regions,
    )

    print("\nHEATMAP ANALYSIS")
    print("=" * 40)

    print(
        "Deviation map:",
        heatmap_path,
    )

    print(
        "Top regions:",
        regions_path,
    )

    print(
        "Top regions detected:",
        len(localization["top_tiles"]),
    )


if __name__ == "__main__":
    test_heatmap()