import unittest
from unittest.mock import patch

from crawler import crawl, parse_page


class WikiCrawlerTests(unittest.TestCase):
    def test_portable_infobox_keeps_label_and_value_together(self):
        url = "https://game.wiki.gg/wiki/Hans_Capon"
        html = """<main><h1>Hans Capon</h1><div id="character">
        <aside class="portable-infobox">
          <div class="pi-data">
            <h3 class="pi-data-label">Location(s)</h3>
            <div class="pi-data-value"><div><a href="/wiki/Rattay">Rattay</a></div></div>
          </div>
        </aside>
        <aside><p>Unrelated sidebar item</p></aside>
        </div></main>"""
        passages, _ = parse_page(url, html)
        self.assertEqual(len(passages), 1)
        self.assertEqual(passages[0].heading, "Hans Capon")
        self.assertEqual(passages[0].text, "Location(s): Rattay")

    def test_druid_infobox_keeps_location_pair(self):
        url = "https://game.wiki.gg/wiki/Hans_Capon"
        html = """<main><h1>Hans Capon</h1><div class="druid-row">
          <div class="druid-label druid-label-location(s)">Location(s)</div>
          <div class="druid-data druid-data-nonempty"><a href="/wiki/Rattay">Rattay</a></div>
        </div></main>"""
        passages, _ = parse_page(url, html)
        self.assertEqual(passages[0].text, "Location(s): Rattay")

    @patch("crawler.time.sleep")
    def test_wiki_browses_category_and_article_instead_of_system_pages(self, _sleep):
        origin = "https://game.wiki.gg"
        seed = origin + "/"
        category = origin + "/wiki/Category:Characters"
        article = origin + "/wiki/Hans_Capon"
        html = """<main><h1>Game Wiki</h1>
        <p>Find details and guides for characters and quests.</p>
        <a href="/wiki/Special%3AAllPages">All pages</a>
        <a href="/wiki/File:Screenshot.png">Screenshot</a>
        <a href="/wiki/Game_Wiki:Community_portal">Community</a>
        <a href="/wiki/Category:Characters">Characters</a></main>"""
        category_html = """<main><h1>Characters</h1>
        <p>Browse the characters who appear in the game.</p>
        <a href="/wiki/Hans_Capon">Hans Capon</a></main>"""
        article_html = """<main><h1>Hans Capon</h1>
        <p>Hans Capon is a character who appears in the game.</p></main>"""
        responses = {origin + "/robots.txt": (404, None, ""), seed: (200, None, html),
                     category: (200, None, category_html), article: (200, None, article_html)}
        calls = []

        def request(url, *, robots):
            calls.append(url)
            return responses[url]

        passages = crawl(seed, 3, request=request)
        self.assertEqual(calls, [origin + "/robots.txt", seed, category, article])
        self.assertEqual([entry.title for entry in passages], ["Game Wiki", "Characters", "Hans Capon"])
