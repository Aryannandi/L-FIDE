import unittest

from src.processors.evidence import build_evidence_summary


class TestEvidenceSummary(unittest.TestCase):
    """Current build_evidence_summary schema."""

    def test_assessment_is_not_determined(self):
        result = build_evidence_summary()
        self.assertEqual(result["assessment"], "NOT_DETERMINED")
        self.assertEqual(result["validated_trigger_count"], 0)
        self.assertEqual(
            result["assessment_scope"],
            "Measurements and experimental indicators only",
        )

    def test_descriptive_measurements_present(self):
        result = build_evidence_summary(
            ela={
                "anomaly_score": 2.4,
                "mean_residual": 1.1,
                "max_residual": 30.0,
                "nonzero_ratio": 0.5,
            },
            entropy={"entropy": 6.2, "edge_density": 0.08, "structured_region": True},
            spatial={"spatial_variance": 180.4},
        )
        descriptive = result["descriptive_measurements"]
        self.assertIn("ela", descriptive)
        self.assertIn("entropy", descriptive)
        self.assertIn("spatial", descriptive)
        self.assertTrue(descriptive["ela"]["available"])
        self.assertEqual(descriptive["entropy"]["entropy"], 6.2)
        self.assertEqual(descriptive["spatial"]["spatial_variance"], 180.4)
        # interpretation stays non-overclaiming
        self.assertIn("not proof", descriptive["ela"]["interpretation"].lower())

    def test_experimental_indicators_not_used_for_assessment(self):
        result = build_evidence_summary(
            localization={"suspicious_tiles": [{"x": 512, "y": 512, "overall_deviation": 3.1}], "top_tiles": []},
            document_consistency={"review_candidates": [3], "page_scores": [], "metrics": []},
        )
        experimental = result["experimental_indicators"]
        self.assertIn("localization", experimental)
        self.assertIn("document_consistency", experimental)
        self.assertFalse(experimental["localization"]["validated"])
        self.assertFalse(experimental["localization"]["used_for_assessment"])
        self.assertEqual(experimental["localization"]["candidate_count"], 1)
        self.assertFalse(experimental["document_consistency"]["used_for_assessment"])
        self.assertEqual(experimental["document_consistency"]["review_candidates"], [3])
        # assessment still NOT_DETERMINED despite indicators
        self.assertEqual(result["assessment"], "NOT_DETERMINED")
        self.assertEqual(result["validated_trigger_count"], 0)

    def test_limitations_are_present_and_honest(self):
        result = build_evidence_summary()
        self.assertTrue(result["limitations"])
        joined = " ".join(result["limitations"]).lower()
        self.assertIn("not establish whether a file is authentic or manipulated", joined)


if __name__ == "__main__":
    unittest.main()
