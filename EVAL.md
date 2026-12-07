# Evaluation

All results come from `evals/` and are saved as dated JSON + Markdown in
[`evals/results/`](evals/results/). The golden set is
[`evals/golden_set.jsonl`](evals/golden_set.jsonl). Evaluations run locally, never against the
live app.

| Split | Questions | Used for |
|---|---|---|
| `tune` | 30 English (+5 Urdu translations) | tuning retrieval and the refusal threshold |
| `heldout` | 20 English (+3 Urdu) | reported only |
| `routing` | 14 English (Assignment 07) | the web search agent's routing decision |

Questions are labelled with document + page range (not chunk ids), so different chunking
strategies are compared fairly.

---

## 1. Web search agent: routing (Assignment 07)

```powershell
uv run python -m evals.run_routing_eval
```

Every routing question runs through the same pipeline as the API: the input guardrail, follow-up
rewrite, hybrid retrieval + rerank (`final` config), then the agent with the real Tavily tool. The
model alone decides whether to call `web_search` (see [DESIGN.md](DESIGN.md#web-search-agent-assignment-07)).

### Questions (q059-q072)

| Route | n | Questions |
|---|---|---|
| **documents** (must not search) | 7 | province-code API (q059), errors 0101 / 0102 (q060, q062), STATL method (q061), physical visit FAQ (q063), FBR helpline (q065, in a screenshot caption), PRAL head office (q066, on the spec's cover page) |
| **web** (must search) | 5 | current FBR Chairman (q064), Sindh Revenue Board website (q067), FBR House street address (q068), current Finance Minister (q071), KPRA website (q072) |
| **none** (neither answers) | 2 | our company's invoice count last week (q069), our private PRAL ticket number (q070) |

The assignment asks for at least 5 / 5 / 2. There are 7 documents questions because q065 and q066
were first written as web questions and turned out to be in the documents (see run 1 below). Web
questions were checked against the **indexed chunks** (including screenshot captions), not only
the PDF text.

**Scoring.** *Search decision* is correct when the model searched for `web` and `none` questions
and did not search for `documents` questions. We fixed this rule before the first run: the
documents cannot answer a `none` question, and only a search can show the web has nothing either.
*Outcome* is correct when `answer_source` equals the expected route: answered from the documents,
answered from the web with URL citations, or refused for `none`.

### Results (final run, 2026-12-07)

Source: [`evals/results/2026-12-07_routing.md`](evals/results/2026-12-07_routing.md) (per question,
with every answer).

| Expected route | n | Search decision correct | Outcome correct |
|---|---|---|---|
| documents | 7 | 100% (7/7) | 100% (7/7) |
| web | 5 | 100% (5/5) | 100% (5/5) |
| none | 2 | 0% (0/2) | 100% (2/2) |
| **all** | **14** | **86% (12/14)** | **100% (14/14)** |

**Routing accuracy: 86%** (search decision). Every answer came from the right place, every web
answer was labelled and cited its URLs, and nothing was invented.

### Extra latency of a web search

| Median total, no search (n=9) | Median total, with search (n=5) | Extra latency of a search | Median time inside Tavily |
|---|---|---|---|
| 20.7 s | 33.2 s | **+12.6 s** | 1.0 s |

Tavily itself is fast (about 1 s per round). Most of the extra time is the **additional Sonnet
turn**: after the search the model reads the six chunks and up to 5-10 web results again and
writes the answer. Three of the five web questions used both search rounds (each round adds a
search and a model turn). The base time (about 20 s) is dominated by CPU reranking, as in
Portfolio 1. The final run made 8 Tavily searches for 14 questions.

### Where the agent chose "wrongly", and why

**q069 and q070 (`none`): refused without searching.** "How many invoices did our company post
last week?" and "What reference number did PRAL give our ticket?" ask for private company data.
The model judged that the public web cannot hold it and refused straight away. The refusal text
was the exact sentence and nothing was invented, so the outcome is correct. Under the rule we
fixed in advance (search for every `none` question), the decision counts as wrong.

We think the model's choice is defensible: a search would cost about 12 s and a Tavily credit to
learn nothing. We kept the stricter rule anyway, so the score is not tuned after seeing results.
A softer rule ("for `none`, either decision is fine if it refuses") would give 100%. The lesson
for the golden set: "neither" questions about public facts that happen to be missing online would
test the search decision better than questions about private data.

### Errors found and fixed during the evaluation (runs 1 and 2)

| Run | Decision | Outcome | What went wrong | Fix |
|---|---|---|---|---|
| [run 1](evals/results/2026-12-07_routing_run1.md) | 67% (8/12) | 75% | q065 (FBR helpline) and q066 (PRAL head office) "answered from the documents instead of searching". They really are in the documents: a screenshot caption of the IRIS manual and the spec's cover page. The questions were checked against PDF text only, which misses captions. **The agent was right; our labels were wrong.** | Relabelled both as `documents` questions with their sources, and added two new web questions (q071, q072) checked against the indexed chunks |
| [run 2](evals/results/2026-12-07_routing_run2.md) | 86% (12/14) | 79% | Three web questions searched, but ended as refusals. A trace showed the cause: after the 2-round search cap the model kept asking for more searches (the tool was still offered) until the loop ran out. The answer was already in the results (e.g. `https://kpra.gov.pk`), but became a refusal labelled `invalid_reply`. | After the cap the model is called with `tool_choice: none` and must answer from what it has; the prompt says one search is usually enough. A refusal after a search now says "I couldn't find this in your documents or on the web." |
| final | 86% (12/14) | **100%** | only q069 / q070, above | none needed |

### Smaller observations

- **Wasted second searches.** On q068 the second query was literally `dummy` (`x` in a debugging
  replay). The model sometimes uses its second round as a throw-away call before answering. It
  costs about 1 s and a Tavily credit, not correctness. A stricter tool description or a
  one-search budget would trade that cost against the ability to refine a weak first query.
- **Mixed answers stay separate.** For q068 the model cited both the documents ("FBR House,
  Islamabad" [1][3][5]) and the web (the street address [W1][W2]). The answer is labelled as web,
  and the two citation lists stay apart in the response.
- **Conflicting web sources.** For q064 one third-party page named a former chairman. The model
  preferred the official FBR list and said the other page looked outdated (rule 7: prefer the
  later date and official sources).
- **Non-determinism.** The same question can take a different path between runs (q064 refused in
  run 2, answered in run 1 and in the final run). Fourteen questions measure the behaviour, but
  not to a precision of single percentage points.

### Why not a threshold rule? The same questions, scored by rerank score

The routing report records the best rerank score of each question's retrieved chunks. A rule
"search when the best score is below *t*" would have made these decisions:

| Rule | Search decision correct |
|---|---|
| current refusal threshold, t = 0.03 | 10/14 (71%) |
| t = 0.15 | 11/14 |
| best possible t (0.32-0.43), **chosen with hindsight on these exact answers** | 12/14 (86%) |
| the agent (no tuning) | 12/14 (86%), outcome 100% |

Even a threshold fitted to the test answers only ties the agent, and its margins are tiny. The
documents questions q060 (0.404) and q062 (0.427) score *below* the web questions q064 (0.488) and
q068 (0.412). On q068 the chunks mention "FBR House, Islamabad", which is topically similar and
scores well, but they lack the street address. Only reading the chunk shows that. A rule would also
not refine its query, notice an outdated page, or say what the documents do and do not contain.
This is the evidence behind the "LLM decides" choice in DESIGN.md.

### Effect on the earlier evaluation

The retrieval metrics below are unchanged: retrieval is identical, and those runs skip the
`routing` split. With web search on, the original `unanswerable` questions about public facts
(e.g. q045 "Punjab Revenue Authority restaurant tax rate", q046 "income tax return deadline") would
now be answered from the web instead of refused. That is the intended new behaviour, so their old
"correctly refused" scores apply to the documents-only mode (`WEB_SEARCH_ENABLED=false`).

---

## 2. Retrieval: configuration comparison (Portfolio 1, tune split, k = 5)

| Config | What changes | hit@5 | recall@5 | MRR |
| --- | --- | --- | --- | --- |
| `baseline` | Fixed 512-token chunks, dense only | 0.720 | 0.660 | 0.451 |
| `structure_dense` | Structure-aware chunks, dense only | 0.800 | 0.720 | 0.640 |
| `structure_hybrid` | + BM25 sparse, RRF fusion | 0.800 | 0.800 | 0.640 |
| **`final`** | + reranker + exact-token and authority boosts | **0.920** | **0.880** | **0.753** |

Source: [`evals/results/2026-11-20_retrieval_comparison.md`](evals/results/2026-11-20_retrieval_comparison.md).
The reranker is the main latency cost (CPU cross-encoder), traded for +12 points of hit rate.

## 3. Answers: `final` config (Portfolio 1, tune split, 30 questions, judge `claude-opus-5-5`)

| Metric | Value |
| --- | --- |
| Faithfulness (answered) | 0.909 |
| Answer correctness (factual F1) | 0.658 |
| Judge: correct / partly / wrong | 24 / 4 / 2 |
| Citation support | 1.000 |
| Unanswerable questions correctly refused | 100% |
| False refusals | 4% |

Source: [`evals/results/2026-11-20_final_full.md`](evals/results/2026-11-20_final_full.md), with
the refusal-threshold sweep and the per-question failure list. Documents-only mode (before web
search).

## 4. Urdu (bonus)

| Asked in | n | hit@5 | recall@5 | MRR |
| --- | --- | --- | --- | --- |
| English original | 8 | 1.000 | 0.929 | 0.857 |
| Urdu translation | 8 | 1.000 | 0.929 | 0.786 |

Source: [`evals/results/2026-11-22_final_ur.md`](evals/results/2026-11-22_final_ur.md).
