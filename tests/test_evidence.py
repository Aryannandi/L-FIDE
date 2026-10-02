from src.processors.evidence import build_evidence_summary


def test_evidence_fusion():

    result = build_evidence_summary(
        ela={
            "anomaly_score": 2.4,
            "requires_review": True,
        },
        entropy={
            "entropy": 6.2,
            "edge_density": 0.08,
            "structured_region": True,
            "requires_review": False,
        },
        spatial={
            "spatial_variance": 180.4,
            "requires_review": True,
        },
        localization={
            "total_tiles": 21,
            "suspicious_tiles": [
                {
                    "x": 512,
                    "y": 512,
                    "overall_deviation": 3.1,
                }
            ],
            "top_tiles": [],
        },
    )

    print("\nEVIDENCE FUSION")
    print("=" * 40)

    print(
        "Assessment:",
        result["assessment"],
    )

    print(
        "Evidence strength:",
        result["evidence_strength"],
    )

    print(
        "Triggered signals:",
        result["triggered_signal_count"],
    )

    print(
        "Available signals:",
        result["available_signal_count"],
    )

    print("\nSignals:")

    for name, signal in result["signals"].items():
        print(
            f"{name}: "
            f"review={signal['requires_review']}"
        )


if __name__ == "__main__":
    test_evidence_fusion()