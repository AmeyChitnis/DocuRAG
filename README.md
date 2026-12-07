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

### Unit tests

Run the automated test suite:

```powershell
python -m unittest discover -s tests -v
```

Alternatively, run the tests using pytest:

```powershell
pytest -q
```

The 22 unit tests cover web crawling, content extraction, index persistence, retrieval, citation validation, abstention and evaluation metrics.

### Evaluation dataset

DocuRAG uses a frozen corpus of the [Python 3.14 tutorial](https://docs.python.org/3.14/tutorial/) and a dataset of 100 golden questions to evaluate retrieval performance and abstention behaviour.

| Question category | Description | Count |
|---|---|---:|
| Factual | Direct questions about documented information | 44 |
| Paraphrased | Questions expressed differently from the source text | 19 |
| German | German-language questions against English documentation | 12 |
| Unanswerable | Questions not sufficiently supported by the corpus | 25 |
| **Total** | | **100** |

Each answerable question specifies expected source pages (`gold`) and answer keywords (`must_contain`). Unanswerable questions test whether the system abstains when insufficient evidence is available.

The frozen corpus and evaluation questions are stored in:

- `eval/corpus.jsonl`
- `eval/questions.jsonl`

### Evaluation metrics

All three retrieval modes — keyword (BM25), vector (TF-IDF with cosine similarity) and hybrid — are evaluated using the following metrics:

| Metric | Description |
|---|---|
| Hit@4 | Whether at least one relevant passage appears in the top four results |
| MRR | Mean Reciprocal Rank of the first relevant result |
| Precision@4 | Proportion of relevant results among the top four retrieval slots |
| nDCG@4 | Ranking quality, accounting for the positions of relevant results |
| Answer contains | Whether the answer includes the expected keywords |
| False refusal rate | Proportion of answerable questions incorrectly refused |
| Correct refusal rate | Proportion of unanswerable questions correctly refused |

### Running the evaluation

Run the evaluation across all three retrieval modes:

```powershell
python evaluate.py
```

Save evaluation results as a baseline:

```powershell
python evaluate.py --save eval/baseline.json
```

Compare current performance against the saved baseline:

```powershell
python evaluate.py --check eval/baseline.json
```

The evaluation runs offline against a frozen corpus, allowing reproducible comparisons between retrieval implementations without changes to the live documentation affecting the results.

### Continuous integration

The GitHub Actions workflow runs automated unit tests and compares evaluation results against the committed baseline.

Performance regressions beyond the configured tolerance cause the evaluation step to fail, helping prevent changes that degrade retrieval quality or abstention performance.

## Results

### Stage 1 — Sparse retrieval baseline

The initial evaluation establishes a quantitative reference for subsequent improvements to retrieval, ranking and abstention.

- **Corpus:** Python 3.14 tutorial
- **Corpus size:** 293 text chunks
- **Evaluation dataset:** 100 golden questions
- **Answerable questions:** 75
- **Unanswerable questions:** 25

#### Overall performance

| Metric | Keyword | Vector | Hybrid |
|---|---:|---:|---:|
| Hit@4 ↑ | **0.520** | 0.507 | **0.520** |
| MRR ↑ | **0.493** | 0.487 | **0.493** |
| Precision@4 ↑ | **0.197** | 0.190 | 0.193 |
| nDCG@4 ↑ | **0.251** | 0.244 | 0.248 |
| Answer contains ↑ | 0.240 | 0.240 | 0.240 |
| False refusal rate ↓ | 0.560 | 0.560 | 0.560 |
| Correct refusal rate ↑ | 1.000 | 1.000 | 1.000 |

↑ Higher is better.  
↓ Lower is better.

#### Hit@4 by question category

| Question category | Keyword | Vector | Hybrid |
|---|---:|---:|---:|
| Factual | **0.818** | 0.795 | **0.818** |
| Paraphrased | 0.158 | 0.158 | 0.158 |
| German | 0.000 | 0.000 | 0.000 |

### Key findings

- **Retrieval comparison:** Keyword and hybrid retrieval achieve the highest overall Hit@4 of 52.0%. Hybrid retrieval provides no observed improvement over keyword retrieval in the current implementation.
- **Paraphrase sensitivity:** Factual questions achieve a substantially higher Hit@4 (81.8%) than paraphrased questions (15.8%), highlighting the limitations of term-based retrieval.
- **Multilingual retrieval:** German-language questions achieve a Hit@4 of 0% across all three retrieval modes.
- **Abstention:** All 25 unanswerable questions are correctly refused. However, 42 of the 75 answerable questions are also refused, resulting in a false refusal rate of 56.0%.

### Regression testing

The regression gate was tested by temporarily increasing the minimum term coverage threshold (`MIN_COVERAGE`) to 0.9.

The following changes were observed in hybrid mode:

| Metric | Baseline | Modified threshold |
|---|---:|---:|
| Hit@4 | 0.520 | 0.093 |
| MRR | 0.493 | 0.087 |
| Precision@4 | 0.193 | 0.023 |
| nDCG@4 | 0.248 | 0.035 |
| Answer contains | 0.240 | 0.027 |
| False refusal rate | 0.560 | 0.960 |
| Correct refusal rate | 1.000 | 1.000 |

The evaluation detected 18 metric regressions across the three retrieval modes. Restoring the original threshold reproduced the baseline results.

### Evaluation limitations

- The evaluation dataset is limited to 100 questions from a single technical documentation corpus.
- Page-level relevance does not necessarily establish passage-level relevance.
- Answer keyword matching is a proxy for answer correctness and does not independently establish factual accuracy or groundedness.
- Retrieval metrics are currently influenced by the evidence filter, rather than measuring raw retrieval quality independently of abstention.

### Next steps

The baseline results motivate further experiments with:

- Dense semantic embeddings
- Multilingual retrieval
- Sparse and dense hybrid retrieval
- Reranking
- Improved evidence filtering and abstention
- Independent retrieval and answer quality evaluation
- Evaluation on additional documentation corpora

## Limits

- Local, single-user prototype with one active corpus and one indexing job per process. Run on the loopback address it prints.
- Discovery uses HTML links within the starting directory. Sites that depend on JavaScript rendering, query parameters, authentication, sitemaps, or links across origins can have incomplete coverage. PDF extraction is outside this scope.
- Sparse vectors use term overlap and can miss paraphrases. The evidence filter is heuristic. Related language can still produce an irrelevant excerpt, and a generated answer can cite a real passage without faithfully reflecting it. Follow citations to verify important answers.
- The bundled sample is a set of original summaries linked to the [Python tutorial](https://docs.python.org/3.14/tutorial/). Building the live index uses the actual page text.
