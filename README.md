![CI](https://github.com/AmeyChitnis/DocuRAG/actions/workflows/ci.yml/badge.svg)
# DocuRAG

DocuRAG is a single-user proof of concept for asking questions about public technical documentation. Give it a docs URL and it builds a searchable local index from linked pages. Each answer links back to the passages that support it.

![DocuRAG answering a Python list question with a linked citation](demo.jpg)

## Run locally

Install [Python 3.14 or later](https://www.python.org/downloads/). Open a terminal in this project folder and run:

```powershell
python app.py
```

Open [DocuRAG on localhost](http://127.0.0.1:8000). All runtime and test dependencies ship with Python. The first launch loads five bundled summaries from four Python tutorial pages and works offline.

1. Click **append() vs. extend()** under **Try asking**. Open the numbered citation to jump to the official documentation or expand the source row to inspect the indexed text.
2. Click **Build index** with the prefilled [Python tutorial URL](https://docs.python.org/3.14/tutorial/) and the default 15-page limit. Watch the number of pages checked and indexed. The completed crawl replaces the active index. The previous index stays searchable while the crawl runs and remains active if the crawl fails.
3. Ask **Is the stop value included in range()?** or **How do I handle a ValueError with try and except?**. Switch among hybrid, vector, or keyword search to compare retrieval.
4. Ask **What is the weather forecast for Berlin tomorrow?** to see the insufficient-evidence state. Use **Restore Python sample** to return to the bundled index.

Try another source by entering its documentation landing page and choosing a limit from 1 to 40. If port 8000 is in use, run `python app.py --port 8001`. The active corpus persists in `data/index.sqlite3`. Use `--db path/to/index.sqlite3` for a separate demo index.

## Optional model answers

Copy `.env.example` to `.env` beside `app.py`. Set `DOCURAG_MODEL` to a model available from your provider and `DOCURAG_API_KEY` if it requires authentication. `DOCURAG_API_BASE` defaults to the OpenAI API and also accepts a trusted Chat Completions-compatible base URL. Restart the app after editing the file. See the [Chat Completions API reference](https://developers.openai.com/api/reference/resources/chat).

With a model configured, DocuRAG sends each question and up to four retrieved passages to that endpoint. The server checks citation IDs against those passages and falls back to local excerpts if the endpoint fails or returns invalid citations. Leave the model unset to use cited extracts without credentials or external model calls.

## How it works

- **Crawl.** Checks `robots.txt` and follows same-origin HTML links under the starting documentation directory, including links in site navigation. Validates redirect targets, checks and pins public IPs, spaces requests by at least 0.8 seconds, honors longer robots delays and request-rate hints, and stops on HTTP 429 or 503. The page count and the 16 MB per-page download and decompression caps are independent. The crawl also caps page attempts and redirect hops.
- **Index.** Prefers the main article, drops common navigation and script blocks, and groups text and code under section headings. It chunks long sections with overlap and stores text, titles, section URLs, and sparse TF-IDF vectors in SQLite. Corpus replacement is transactional.
- **Search and answer.** Ranks passages by cosine similarity, BM25, or a blend. Minimum term coverage filters weak matches. Local answers quote selected passages. Optional model answers synthesize the retrieved text and reference the same sources.
- **Location questions.** For forms such as `Where can I find …?`, DocuRAG looks for a location field on the subject’s article or a statement that explicitly places the subject somewhere. Rebuild an older wiki index to include newly extracted infobox fields.

## Tests and evaluation

```powershell
python -m unittest discover -s tests -v
python evaluate.py
python evaluate.py --live
```

The first two commands run offline. The evaluation checks five questions across all three retrieval modes for matching citations, expected answer text, and abstention. The live option builds a temporary index from the current Python tutorial. It needs web access and its results can change as the docs evolve. Both runs leave your active index alone.

## Limits

- Local, single-user prototype with one active corpus and one indexing job per process. Run on the loopback address it prints.
- Discovery uses HTML links within the starting directory. Sites that depend on JavaScript rendering, query parameters, authentication, sitemaps, or links across origins can have incomplete coverage. PDF extraction is outside this scope.
- Sparse vectors use term overlap and can miss paraphrases. The evidence filter is heuristic. Related language can still produce an irrelevant excerpt, and a generated answer can cite a real passage without faithfully reflecting it. Follow citations to verify important answers.
- The bundled sample is a set of original summaries linked to the [Python tutorial](https://docs.python.org/3.14/tutorial/). Building the live index uses the actual page text.
