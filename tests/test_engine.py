import cv2

from src.processors.spatial import analyze_spatial


IMAGE_PATH = "test.png"


def test_spatial():
    image = cv2.imread(IMAGE_PATH)

    if image is None:
        print("Could not load image")
        return

    result = analyze_spatial(image)

    print("Spatial analysis:")
    print(result)


if __name__ == "__main__":
    test_spatial()