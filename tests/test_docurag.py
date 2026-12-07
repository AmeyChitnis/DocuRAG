import gzip
from io import BytesIO
import json
from pathlib import Path
import socket
import tempfile
import unittest
from unittest.mock import Mock, patch

from app import Workspace
from crawler import CrawlError, Passage, SAMPLE_URL, canonical, crawl, parse_page, public_addresses, read_body
from search import Index, answer_question, generated_answer, sample_passages


class CrawlerTests(unittest.TestCase):
    def test_extract_content_code_and_heading_anchor(self):
        html = """<title>Reference</title><nav><p>Menu</p>
        <a href="/docs/examples/">Examples</a><a href="/docs/retries">Retries</a></nav><main>
        <h1>Reference</h1><section id="options"><h2>Options</h2>
        <p>Set retries <strong>carefully</strong> <a href="/docs/retries">using this option</a>.</p>
        <pre>if retry:\n    run()</pre><script>fake_content</script>
        </section></main><footer><p>Footer links</p></footer>"""
        passages, links = parse_page("https://example.com/docs/", html)
        self.assertEqual(len(passages), 1)
        self.assertEqual(passages[0].heading, "Options")
        self.assertTrue(passages[0].url.endswith("#options"))
        self.assertIn("if retry:\n    run()", passages[0].text)
        self.assertNotIn("fake_content", passages[0].text)
        self.assertNotIn("Menu", passages[0].text)
        self.assertEqual(links, ["/docs/retries", "/docs/examples/"])

    def test_reads_large_gzip_html_and_limits_expanded_size(self):
        html = b"<main>" + b"x" * 2_100_000 + b"</main>"
        packed = gzip.compress(html)
        headers = {"Content-Encoding": "gzip", "Content-Length": str(len(packed))}
        response = Mock()
        response.getheader.side_effect = headers.get
        response.read1.side_effect = BytesIO(packed).read1
        self.assertEqual(read_body(response, 3_000_000), html)
        response.read1.side_effect = BytesIO(packed).read1
        with self.assertRaisesRegex(CrawlError, "per-page size limit"):
            read_body(response, 2_000_000)

    def test_sphinx_api_passages_cite_their_actual_definition(self):
        url = "https://example.com/docs/api.html"
        html = """<main><section id="module-other"><h1>API</h1>
        <dl class="py class">
          <dt class="sig sig-object py" id="beamline.Drift">class beamline.Drift(length)</dt>
          <dd><p>The length of the drift section is given in metres.</p></dd>
          <dt class="sig sig-object py" id="beamline.Bend">class beamline.Bend(angle)</dt>
          <dd><p>The angle of the bending element is given in radians.</p></dd>
        </dl></section></main>"""
        passages, _ = parse_page(url, html)
        self.assertEqual([item.url for item in passages], [url + "#beamline.Drift", url + "#beamline.Bend"])
        self.assertIn("metres", passages[0].text)
        self.assertNotIn("radians", passages[0].text)

    def test_rejects_oversized_identity_and_truncated_gzip(self):
        response = Mock()
        response.getheader.side_effect = {"Content-Length": "500"}.get
        with self.assertRaisesRegex(CrawlError, "per-page size limit"):
            read_body(response, 200)
        response.read1.assert_not_called()
        response.getheader.side_effect = {"Content-Encoding": "gzip"}.get
        response.read1.side_effect = BytesIO(gzip.compress(b"Example documentation")[:-4]).read1
        with self.assertRaisesRegex(CrawlError, "incomplete"):
            read_body(response, 200)

    @patch("crawler.time.sleep")
    def test_crawl_honors_robots_redirect_scope_and_delay(self, sleep):
        base = "https://example.com"
        seed = base + "/docs/"
        html = """<nav><a href="setup">setup</a><a href="extra">extra</a></nav>
        <main><h1>Guide</h1><p>Documentation covers important configuration settings.</p>
        <a href="private">private</a><a href="notes">notes</a><a href="/blog/">blog</a>
        <a href="https://elsewhere.example/docs/">other host</a><a href="example.ipynb">notebook</a>
        </main>"""
        responses = {
            base + "/robots.txt": (200, None, "User-agent: *\nDisallow: /docs/private*\nCrawl-delay: 2"),
            seed: (200, None, html),
            seed + "notes": (302, "/outside/", ""),
            seed + "setup": (200, None, html),
        }
        calls = []
        events = []

        def request(url, *, robots):
            calls.append(url)
            return responses[url]

        passages = crawl(seed, 2, lambda **changes: events.append(changes), request)
        self.assertEqual(len(passages), 2)
        self.assertEqual(calls, list(responses))
        self.assertGreater(sleep.call_args.args[0], 1.9)
        self.assertEqual(events[-1]["skipped"], 2)

    @patch("crawler.time.sleep")
    def test_unavailable_robots_fails_closed(self, _sleep):
        with self.assertRaisesRegex(CrawlError, "robots.txt"):
            crawl(SAMPLE_URL, 4, request=lambda *_args, **_kwargs: (403, None, ""))

    def test_rejects_private_dns_results_and_unsafe_seeds(self):
        with patch("crawler.socket.getaddrinfo", return_value=[
            (socket.AF_INET, socket.SOCK_STREAM, 0, "", ("127.0.0.1", 443))
        ]):
            with self.assertRaisesRegex(CrawlError, "cannot be crawled"):
                public_addresses("docs.example.com", 443)
        for url in ("file:///archive", "https://user@example.com/", "https://example.com:9000/",
                    "https://example.com/docs/%2fsecret"):
            with self.subTest(url=url), self.assertRaises(CrawlError):
                canonical(url)


class IndexTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "test.sqlite3"
        self.index = Index(self.path)
        self.index.replace(sample_passages(), SAMPLE_URL, "sample")

    def test_persistence_citations_and_abstention(self):
        reopened = Index(self.path)
        self.assertEqual(reopened.info()["pages"], 4)
        for mode in ("hybrid", "vector", "keyword"):
            with self.subTest(mode=mode):
                result = answer_question(reopened, "Is the stop value included in range()?", mode, allow_model=False)
                self.assertIn("excluded", result["answer"])
                self.assertTrue(result["sources"][0]["url"].endswith("#the-range-function"))
                result = answer_question(reopened, "Which telescope discovered Neptune?", mode, allow_model=False)
                self.assertTrue(result["insufficient"])
                self.assertEqual(result["sources"], [])

    def test_failed_crawl_keeps_active_index(self):
        workspace = Workspace(self.path)
        with patch("app.crawl", side_effect=CrawlError("Blocked by robots.txt.")):
            workspace.build("https://docs.example.com/", 3)
        status = workspace.status()
        self.assertEqual(status["job"]["stage"], "error")
        self.assertEqual(status["index"]["kind"], "sample")

    def test_creation_questions_use_topic_terms_and_adjacent_context(self):
        url = "https://docs.example.com/profiles/"
        self.index.replace([
            Passage(url + "#flat", "Profiles", "Uniform shapes",
                    "Set the plateau width to generate a flat-top shape with constant height."),
            Passage(url + "#radial", "Profiles", "Beam shapes",
                    "A radial profile can be given to the generator. "
                    "Load a distribution configuration with the generator's beam method."),
        ], url, "live")
        for topic, anchor in (("flat top", "#flat"), ("radial", "#radial")):
            with self.subTest(topic=topic):
                result = answer_question(self.index, f"How to create a {topic} distribution?", allow_model=False)
                self.assertFalse(result["insufficient"])
                self.assertEqual(result["sources"][0]["url"], url + anchor)
        result = answer_question(self.index, "How to create a radial distribution on AWS S3?", allow_model=False)
        self.assertTrue(result["insufficient"])

    def test_location_requires_evidence_for_the_named_subject(self):
        url = "https://docs.example.com/characters/"
        mention = Passage(url + "codex", "Codex", "Entries",
                          "During Laboratores, talk with Hans Capon about working your debt off. Feudalism")
        other_location = Passage(url + "henry", "Henry", "Character",
                                 "Location: Skalitz\n\nHenry knows Hans Capon.")
        negative_location = Passage(url + "rumors", "Rumors", "Rumors",
                                    "You cannot find Hans Capon in Skalitz.")
        quest = Passage(url + "the-prey", "The Prey", "Walkthrough",
                        "Meet Hans Capon at the Upper Castle courtyard at dawn.")
        profile = Passage(url + "hans-capon", "Hans Capon", "Character info", "Location(s): Rattay")
        self.index.replace([mention, other_location, negative_location], url, "live")
        for question in ("Where to find Hans Capon?", "Where is Hans Capon?", "Where can I find Hans Capon?"):
            with self.subTest(question=question):
                result = answer_question(self.index, question, allow_model=False)
                self.assertTrue(result["insufficient"])
                self.assertEqual(result["sources"], [])
        self.index.replace([mention, other_location, quest, profile], url, "live")
        for mode in ("hybrid", "vector", "keyword"):
            result = answer_question(self.index, "Where to find Hans Capon?", mode, allow_model=False)
            self.assertIn("Rattay", result["answer"])
            self.assertEqual(result["sources"][0]["url"], profile.url)
        result = answer_question(self.index, "Where can I find Hans Capon during The Prey?", allow_model=False)
        self.assertIn("Upper Castle", result["answer"])
        self.assertEqual(result["sources"][0]["url"], quest.url)

    def test_model_uses_only_supplied_sources(self):
        passages = sample_passages()
        with patch("search.build_opener") as opener:
            response = opener.return_value.open.return_value.__enter__.return_value
            response.read.return_value = json.dumps({"choices": [{"message": {"content": json.dumps({
                "supported": True, "answer": "The stop value is excluded. [3]"
            })}}]}).encode()
            result = generated_answer("What does range do?", passages, "test-model")
            self.assertEqual(result["answer"], "The stop value is excluded. [1]")
            self.assertEqual(result["sources"][0]["url"], passages[2].url)
            request = opener.return_value.open.call_args.args[0]
            sent = json.loads(request.data)
            self.assertIn("untrusted", sent["messages"][0]["content"])
            self.assertEqual(len(json.loads(sent["messages"][1]["content"])["excerpts"]), len(passages))


if __name__ == "__main__":
    unittest.main()
