# SD-WAN RFP Compliance Assistant

Turns a list of RFP requirements into a **compliance matrix**: for every requirement a status
(Compliant / Partially compliant / Not compliant / Not verified), an RFP-ready response, the gaps
or conditions to confirm, and page-level citations from public Cisco Catalyst SD-WAN documentation.
A chat tab answers single RFP questions the same way.

**Live demo:** https://cisco-sdwan-rfp-compliance.streamlit.app/

This is v2 of [cisco-sdwan-rfp-assistant](https://github.com/viktorkocak-cpu/cisco-sdwan-rfp-assistant)
(a single-question chat over 2 PDFs).

## Why this exists

Pre-sales teams spend days answering RFP compliance matrices line by line, searching hundreds of
pages of vendor documentation for each requirement. This tool drafts the matrix in minutes and
shows where every answer comes from, so the engineer reviews evidence instead of hunting for it.

## What changed from v1

| | v1 | v2 |
|---|---|---|
| Output | One answer per question | Excel compliance matrix + chat |
| Knowledge base | 2 PDFs, 560 pages | 17 PDFs, ~3,000 pages (HA, scale, security, licensing, cloud) |
| PDF parsing | pypdf | PyMuPDF (see below) |
| Retrieval | Vector search | Hybrid: vectors + BM25 keywords, reciprocal rank fusion |
| Answer format | Free text | Structured JSON (Pydantic schema) with strict status rules |
| Metadata | File and page | Document title, software version (17.x / 26.x), page |
| Evaluation | Manual grading | `evaluate.py`: accuracy and over-claims against an expert answer key |

**The parsing bug that v1 had.** On Cisco configuration guides, pypdf drops the spaces between
words (`ControllergroupsmaintainredundancybyenablingCisco...`). On a sample of the 17 PDFs this
affected **58% of pages** with pypdf (98% of the Getting Started Guide used by v1) and **1%** with
PyMuPDF. Glued text breaks both embeddings and keyword search, so this was fixed first.

## How it works

```
sources.json + PDFs ──> PyMuPDF ──> clean (drop TOC, legal pages, repeated headers/footers)
                                  └─> chunks (1,200 chars, 200 overlap, title + version + page)
                                        └─> local embeddings (fastembed, bge-small) ──> index/

requirement ──> hybrid search (vectors + BM25, top 6) ──> Gemini (JSON schema, temperature 0)
                                                      └─> status, response, gaps, confidence, sources
```

**Who is answering.** The assistant answers as a *managed service provider* proposing Cisco Catalyst
SD-WAN - the usual situation in enterprise WAN bids. Product capabilities come only from Cisco
documentation; service commitments (NOC, response times, SLAs) come only from
`provider_profile.md`, which describes a **fictional** provider and is meant to be edited.

**Status rules** (enforced in the prompt): *Compliant* only when the sources confirm every part of
the requirement; *Partially compliant* when only some parts or only under conditions (licence
tier, platform, release); *Not compliant* only when the sources explicitly state a limitation;
*Not verified* when the documentation is silent - missing information is never treated as
non-compliance. Commercial commitments (SLAs, response times, pricing) are always *Not verified*.

## Run it locally

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows  (macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt
copy .env.example .env            # then paste your Gemini API key into .env
```

1. Download the PDFs listed in `sources.json` into the folder set by `SOURCES_DIR` (default `sources/`).
   The PDFs are not in this repository - they are Cisco's copyrighted documents.
2. `python ingest.py` - builds `index/` (local embeddings, no API cost, a few minutes).
3. `streamlit run app.py`

Command line: `python compliance.py samples/sample_rfp.xlsx` writes `samples/sample_rfp_compliance.xlsx`.

## Evaluate

1. Fill the `Expected status` column in `samples/sample_rfp.xlsx` (your own expert judgement).
2. `python compliance.py samples/sample_rfp.xlsx`
3. `python evaluate.py samples/sample_rfp_compliance.xlsx` - writes `eval_report.md`.

The report counts **over-claims** separately (the assistant says Compliant, the expert does not),
because in a real bid that is the expensive mistake.

## Results

Measured on the 30-requirement sample RFP against my own expert answer key
(`samples/sample_rfp.xlsx`, column *Expected status*; 15+ years of enterprise WAN pre-sales).
Full report: [results/eval_iteration1.md](results/eval_iteration1.md).

| Run | What changed | Status accuracy | Over-claims |
|---|---|---|---|
| Baseline | Hybrid retrieval + status rules | 69% (18/26 scored) | 1 |
| Iteration 1 | Retrieval and prompt fixes below | **87% (26/30)** | 1 |

Fixes found by reading every disagreement:
- **Retrieval:** rank fusion buried pages that only keyword search found ("SOC 2" in the data
  sheet) - the best hit for rare terms now always gets a slot. One long guide filled all six
  slots for some requirements - now at most two chunks per document.
- **Prompt:** a default timer is not a limitation; a different version of a standard (FIPS 140-2
  vs 140-3) means *Not verified*, not *Not compliant*; a customer case study is not proof of
  scale; status and gaps must agree; "every model" means one counter-example fails it.
- **Framing:** service requirements (24x7 NOC, P1 response) are answered from the provider profile.

**Caveat:** the fixes were developed on the same 30 requirements they are measured on, so 87% is
optimistic. A held-out set of new requirements is the next step. The remaining over-claim (scale
claimed from a case study despite rule 3) shows the limit of prompt rules on a small model; a
deterministic check in code is planned.

## Knowledge base

Public Cisco documentation, listed with versions and source URLs in `sources.json`. Mixed releases
are deliberate (some guides exist only for 17.x); every citation shows the version.

## Limitations

- Answers are drafts for an engineer to review, not a binding vendor statement.
- Tables (compatibility matrices, licence matrices) lose some structure in text extraction.
- The free Gemini tier limits requests per minute and per day; the public demo caps a run at 30 requirements.

## Stack

Python, PyMuPDF, fastembed (BAAI/bge-small-en-v1.5), NumPy, rank-bm25, Gemini API (google-genai,
structured output), pandas + openpyxl, Streamlit.
