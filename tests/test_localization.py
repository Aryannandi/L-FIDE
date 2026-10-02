from pathlib import Path

import cv2

from src.processors.localization import analyze_tiles


IMAGE_PATH = Path("tests/inputs/test.jpeg")


def test_localization():
    if not IMAGE_PATH.exists():
        print(f"Image not found: {IMAGE_PATH}")
        return

    image = cv2.imread(str(IMAGE_PATH))

    if image is None:
        print("Unable to read image")
        return

    result = analyze_tiles(image)

    print("\nTILE LOCALIZATION")
    print("=" * 40)

    print(
        "Image:",
        result["image_width"],
        "x",
        result["image_height"],
    )

    print("Tile size:", result["tile_size"])
    print("Total tiles:", result["total_tiles"])

    print("\nSuspicious tiles:")

    for tile in result["suspicious_tiles"]:
        print(
            f"x={tile['x']}, "
            f"y={tile['y']}, "
            f"w={tile['width']}, "
            f"h={tile['height']}, "
            f"deviation={tile['overall_deviation']}"
        )

    print("\nAll tile deviations:")

    for tile in result["all_tiles"]:
        print(
            f"x={tile['x']}, "
            f"y={tile['y']}, "
            f"deviation={tile['overall_deviation']}"
        )

    print("\nTOP 5 DEVIATIONS:")

    for tile in result["top_tiles"]:
        print(
            f"x={tile['x']}, "
            f"y={tile['y']}, "
            f"w={tile['width']}, "
            f"h={tile['height']}, "
            f"deviation={tile['overall_deviation']}"
        )


if __name__ == "__main__":
    test_localization()