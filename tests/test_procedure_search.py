from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from crawler import Passage
from search import Index, answer_question


class ProcedureSearchTests(unittest.TestCase):
    def test_prefers_callable_example_over_api_signature_and_similar_names(self):
        url = "https://example.com/docs/"
        with TemporaryDirectory() as folder:
            index = Index(Path(folder) / "index.sqlite3")
            index.replace([
                Passage(url + "#tracking", "Reference", "Tracking",
                        "Add a drift tracking method with drift_kick_drift. "
                        "The drift setting controls the drift integration steps."),
                Passage(url + "api.html#drift", "API", "Drift", "class optics.Drift(length: float)"),
                Passage(url + "#quickstart", "Reference", "Quickstart",
                        "Define a sample beamline.\n\nbeamline = optics.Segment(\n"
                        "    elements=[optics.Drift(length=1.0)]\n)"),
            ], url, "live")
            for mode in ("hybrid", "vector", "keyword"):
                with self.subTest(mode=mode):
                    answer = answer_question(index, "How to add a Drift?", mode, allow_model=False)
                    self.assertIn("optics.Drift(length=1.0)", answer["answer"])
                    self.assertEqual(answer["sources"][0]["url"], url + "#quickstart")

    def test_qualified_question_does_not_turn_into_a_bare_identifier_lookup(self):
        url = "https://example.com/docs/"
        with TemporaryDirectory() as folder:
            index = Index(Path(folder) / "index.sqlite3")
            index.replace([
                Passage(url, "Beamline", "Example", "Create a sample beamline with optics.Drift(length=1.0)."),
            ], url, "live")
            answer = answer_question(index, "How do I add a Drift to an S3 bucket?", allow_model=False)
            self.assertTrue(answer["insufficient"])
