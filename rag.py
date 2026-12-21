"""
Core RAG logic for the SD-WAN RFP Compliance Assistant (v2).

Pipeline:
  1. load_pages()    - read every PDF listed in sources.json with PyMuPDF, page by page
  2. clean_pages()   - drop table-of-contents pages and repeated headers/footers
  3. chunk_pages()   - cut pages into overlapping chunks tagged with title, version and page
  4. embed()         - turn chunks into vectors with a local model (no API, no cost)
  5. build_index()   - save vectors + chunk metadata into index/
  6. Index.search()  - hybrid retrieval: vector similarity + BM25 keywords, fused by rank
  7. answer()        - free-text answer with citations (chat tab)
  8. assess()        - structured compliance verdict for one RFP requirement (matrix tab)

Why PyMuPDF and not pypdf (used in v1): on the Cisco configuration guides pypdf drops the
spaces between words ("ControllergroupsmaintainredundancybyenablingCisco..."), which ruins
both embeddings and keyword search. On a sample of the 17 PDFs this affected 58% of pages
with pypdf and 1% with PyMuPDF.
"""

import json
import os
import re
import time
from collections import Counter
from pathlib import Path
from typing import Literal

import numpy as np
from dotenv import load_dotenv
from pydantic import BaseModel, Field

load_dotenv()

BASE_DIR = Path(__file__).parent
SOURCES_DIR = Path(os.getenv("SOURCES_DIR", "sources"))
if not SOURCES_DIR.is_absolute():
    SOURCES_DIR = (BASE_DIR / SOURCES_DIR).resolve()
MANIFEST_FILE = BASE_DIR / "sources.json"
INDEX_DIR = BASE_DIR / "index"
VECTORS_FILE = INDEX_DIR / "vectors.npy"
CHUNKS_FILE = INDEX_DIR / "chunks.json"
STATS_FILE = INDEX_DIR / "stats.json"

# Model names can be changed in .env (or Streamlit Secrets) without touching the code.
CHAT_MODEL = os.getenv("CHAT_MODEL", "gemini-3.5-flash-lite")
EMBED_MODEL = os.getenv("EMBED_MODEL", "BAAI/bge-small-en-v1.5")

CHUNK_SIZE = 1200      # characters per chunk
CHUNK_OVERLAP = 200    # characters shared by neighbouring chunks
MIN_CHUNK = 150        # skip tiny leftovers and near-empty pages
EMBED_BATCH = 64       # chunks embedded per progress step
RRF_K = 60             # constant for reciprocal rank fusion (standard value)


# ---------- 1. Load and clean documents ----------

def load_manifest() -> list[dict]:
    """sources.json lists every PDF with a readable title, its software version and a source URL."""
    return json.loads(MANIFEST_FILE.read_text(encoding="utf-8"))


COPYRIGHT = re.compile(r"©\s*\d{4}[^.]*?(?:All rights reserved\.?)(?:\s*Page \d+ of \d+)?", re.I)
CHAPTER_TOC = re.compile(r"on page \d+", re.I)
LEGAL = "SPECIFICATIONS AND INFORMATION REGARDING THE PRODUCTS"  # trademark/legal page in Cisco books


def _norm(line: str) -> str:
    """Normalise a line so that 'Page 12' and 'Page 13' count as the same header/footer."""
    return re.sub(r"\d+", "#", line.strip().lower())


def _is_toc(lines: list[str], page_index: int) -> bool:
    """Table-of-contents pages add noise: they match many queries but answer none."""
    text = " ".join(lines)
    if len(CHAPTER_TOC.findall(text)) >= 3 or len(re.findall(r"\.{8,}", text)) >= 3:
        return True  # chapter mini-TOC ("Configure X, on page 12") or dot leaders ("HA......5")
    if page_index < 30 and len(lines) >= 10:
        numbered = sum(bool(re.search(r"\s\d{1,4}$", line)) or line.isdigit() for line in lines)
        return numbered / len(lines) >= 0.4
    return False


def clean_pages(raw_pages: list[str]) -> list[tuple[int, str]]:
    """Return (page_number, text) for useful pages, without TOCs and repeated headers/footers."""
    split = [[line.strip() for line in text.splitlines() if line.strip()] for text in raw_pages]

    # A header/footer is a line repeated on many pages. Long ones ("Cisco Catalyst SD-WAN Security
    # Configuration Guide, Releases 26.x and Later") are removed wherever PyMuPDF places them.
    # Short ones ("Note", "Yes", "Single Tenant (ST)") are often table content, so they are removed
    # only from the first and last lines of a page.
    anywhere, edges = Counter(), Counter()
    for lines in split:
        anywhere.update({_norm(line) for line in lines})
        edges.update({_norm(line) for line in lines[:3] + lines[-3:]})
    limit = max(3, 0.3 * len(split))
    long_repeated = {l for l, c in anywhere.items() if c >= limit and 25 <= len(l) < 200}
    short_edge = {l for l, c in edges.items() if c >= limit and len(l) < 25}

    cleaned = []
    for index, lines in enumerate(split):
        if _is_toc(lines, index) or LEGAL in " ".join(lines[:40]).upper():
            continue
        n = len(lines)
        kept = [line for j, line in enumerate(lines)
                if _norm(line) not in long_repeated
                and not ((j < 3 or j >= n - 3) and _norm(line) in short_edge)]
        text = COPYRIGHT.sub(" ", " ".join(kept))
        text = " ".join(text.split())
        if len(text) >= MIN_CHUNK:
            cleaned.append((index + 1, text))
    return cleaned


def load_pages(manifest: list[dict] | None = None) -> list[dict]:
    """One record per useful PDF page: file, title, version, page number, text."""
    import pymupdf  # imported here so the web app does not need it at runtime

    manifest = manifest or load_manifest()
    pages = []
    for doc in manifest:
        path = SOURCES_DIR / doc["file"]
        if not path.exists():
            print(f"  WARNING: {doc['file']} not found in {SOURCES_DIR} - skipped")
            continue
        with pymupdf.open(path) as pdf:
            raw = [page.get_text() for page in pdf]
        for number, text in clean_pages(raw):
            pages.append({"doc": doc["file"], "title": doc["title"], "version": doc["version"],
                          "page": number, "text": text})
        print(f"  {doc['file']}: {len(raw)} pages read")
    if not pages:
        raise RuntimeError(f"No PDF text loaded. Check SOURCES_DIR ({SOURCES_DIR}) and sources.json.")
    return pages


# ---------- 2. Chunking ----------

def split_text(text: str) -> list[str]:
    """Cut text into ~CHUNK_SIZE pieces that overlap and end on a word boundary."""
    pieces, start = [], 0
    while start < len(text):
        end = min(start + CHUNK_SIZE, len(text))
        if end < len(text):
            space = text.rfind(" ", start + CHUNK_SIZE // 2, end)
            end = space if space > 0 else end
        pieces.append(text[start:end].strip())
        if end >= len(text):
            break
        start = end - CHUNK_OVERLAP
        space = text.find(" ", start, end)
        start = space + 1 if space >= 0 else start
    return [p for p in pieces if len(p) >= MIN_CHUNK] or pieces[:1]


def chunk_pages(pages: list[dict]) -> list[dict]:
    chunks = []
    for page in pages:
        for piece in split_text(page["text"]):
            chunks.append({"id": len(chunks), "doc": page["doc"], "title": page["title"],
                           "version": page["version"], "page": page["page"], "text": piece})
    return chunks


# ---------- 3. Embeddings ----------
# Embeddings run locally on the CPU (fastembed + a small open model): no API quota, no cost.
# The model (~70 MB) downloads automatically the first time.

_embedder = None


def get_embedder():
    global _embedder
    if _embedder is None:
        from fastembed import TextEmbedding
        _embedder = TextEmbedding(EMBED_MODEL)
    return _embedder


def embed(texts: list[str], kind: str) -> np.ndarray:
    """Unit-length vectors. kind = "passage" for documents, "query" for questions."""
    model = get_embedder()
    if kind == "query":
        vectors = list(model.query_embed(texts))
    else:
        vectors = []
        for i in range(0, len(texts), EMBED_BATCH):
            vectors.extend(model.passage_embed(texts[i:i + EMBED_BATCH]))
            print(f"  embedded {min(i + EMBED_BATCH, len(texts))}/{len(texts)} chunks", end="\r")
        print()
    array = np.array(vectors, dtype=np.float32)
    array /= np.linalg.norm(array, axis=1, keepdims=True)  # so dot product = cosine similarity
    return array


def passage_text(chunk: dict) -> str:
    """The document title is embedded with every chunk, so 'HA guide, page 20' keeps its context."""
    return f"{chunk['title']} ({chunk['version']}). {chunk['text']}"


# ---------- 4. Build and load the index ----------

def build_index() -> dict:
    pages = load_pages()
    chunks = chunk_pages(pages)
    print(f"Loaded {len(pages)} useful pages, created {len(chunks)} chunks. Embedding...")
    vectors = embed([passage_text(c) for c in chunks], "passage")
    INDEX_DIR.mkdir(exist_ok=True)
    np.save(VECTORS_FILE, vectors)
    CHUNKS_FILE.write_text(json.dumps(chunks, ensure_ascii=False), encoding="utf-8")
    per_doc = Counter(c["doc"] for c in chunks)
    stats = {"chunks": len(chunks), "pages": len(pages), "embed_model": EMBED_MODEL,
             "documents": [{**d, "chunks": per_doc.get(d["file"], 0)} for d in load_manifest()]}
    STATS_FILE.write_text(json.dumps(stats, indent=1, ensure_ascii=False), encoding="utf-8")
    return stats


STOPWORDS = set("""a an and are as at be by can for from has have how if in into is it its of on or
shall should that the their this to under use used using what when which will with within must
does do solution vendor support supports supported provide provides""".split())


def tokenize(text: str) -> list[str]:
    """Keeps technical terms whole ("aes-256", "140-3", "17.9.1a"). Terms that contain digits also
    add their parts, so "FIPS 140-3" still matches a page that says "FIPS 140-2". Plain hyphenated
    words ("cloud-hosted") are not split: counting them three times drowned out rarer terms."""
    tokens = []
    for token in re.findall(r"[a-z0-9]+(?:[-.][a-z0-9]+)*", text.lower()):
        if token in STOPWORDS or (len(token) == 1 and not token.isdigit()):
            continue
        tokens.append(token)
        if ("-" in token or "." in token) and any(ch.isdigit() for ch in token):
            tokens.extend(part for part in re.split(r"[-.]", token) if part and part not in STOPWORDS)
    return tokens


RARE_IDF = 5.5   # a term in fewer than ~0.4% of chunks, e.g. "soc", "fips", "megaport"


class Index:
    """Vectors + chunks + a BM25 keyword index, searched together."""

    def __init__(self, vectors: np.ndarray, chunks: list[dict]):
        from rank_bm25 import BM25Okapi
        self.vectors = vectors
        self.chunks = chunks
        self.bm25 = BM25Okapi([tokenize(passage_text(c)) for c in chunks])

    @classmethod
    def load(cls) -> "Index":
        if not VECTORS_FILE.exists() or not CHUNKS_FILE.exists():
            raise RuntimeError("Index not found. Run: python ingest.py")
        vectors = np.load(VECTORS_FILE)
        chunks = json.loads(CHUNKS_FILE.read_text(encoding="utf-8"))
        if len(vectors) != len(chunks):
            raise RuntimeError("Index files do not match. Run: python ingest.py")
        return cls(vectors, chunks)

    def search(self, question: str, k: int = 6, candidates: int = 50, per_doc: int = 2) -> list[dict]:
        """Hybrid search. Vectors find paraphrases ("redundant controllers" ~ "controller HA"),
        BM25 finds exact terms vectors often miss ("FIPS", "AES-256-GCM", "SOC 2").
        Reciprocal rank fusion combines both rankings without tuning weights, plus two safeguards
        found in evaluation:
          - the best keyword hit, the best vector hit and the best hit for up to two rare terms
            are always kept (otherwise a page only BM25 finds, like "SOC 2" in the data sheet,
            is outvoted by pages both methods rank as merely "good");
          - at most `per_doc` chunks per document, so one long guide cannot fill every slot."""
        terms = tokenize(question)
        dense = self.vectors @ embed([question], "query")[0]
        dense_rank = np.argsort(-dense)[:candidates]
        keyword = self.bm25.get_scores(terms)
        full_keyword_rank = np.argsort(-keyword)
        keyword_rank = full_keyword_rank[:candidates]

        fused = Counter()
        for rank, i in enumerate(dense_rank):
            fused[int(i)] += 1 / (RRF_K + rank)
        for rank, i in enumerate(keyword_rank):
            if keyword[i] > 0:
                fused[int(i)] += 1 / (RRF_K + rank)

        order = []
        if keyword[keyword_rank[0]] > 0:
            order.append(int(keyword_rank[0]))
        rare = sorted({t for t in terms if self.bm25.idf.get(t, 0) >= RARE_IDF},
                      key=lambda t: -self.bm25.idf[t])[:2]
        for term in rare:
            hit = next((int(i) for i in full_keyword_rank if term in self.bm25.doc_freqs[i]), None)
            if hit is not None:
                order.append(hit)
        order.append(int(dense_rank[0]))
        order += [i for i, _ in fused.most_common()]

        picked, per_document = [], Counter()
        for i in order:
            doc = self.chunks[i]["doc"]
            if i in picked or per_document[doc] >= per_doc:
                continue
            picked.append(i)
            per_document[doc] += 1
            if len(picked) == k:
                break
        for i in order:  # fewer documents than slots: fill without the cap
            if len(picked) == k:
                break
            if i not in picked:
                picked.append(i)
        return [{**self.chunks[i], "similarity": float(dense[i])} for i in picked]


# ---------- 5. Gemini ----------

class QuotaExceeded(RuntimeError):
    """The free-tier daily limit is used up; retrying today will not help."""


def get_client(api_key: str | None = None):
    from google import genai
    key = api_key or os.getenv("GEMINI_API_KEY")
    if not key:
        raise RuntimeError("GEMINI_API_KEY is missing. Put it into the .env file.")
    return genai.Client(api_key=key)


def _generate(client, prompt: str, config=None):
    for attempt in range(4):
        try:
            return client.models.generate_content(model=CHAT_MODEL, contents=prompt, config=config)
        except Exception as error:
            message = str(error)
            rate_limited = "429" in message or "RESOURCE_EXHAUSTED" in message
            if rate_limited and ("per day" in message.lower() or "PerDay" in message):
                raise QuotaExceeded("Gemini daily free-tier quota reached. Try again tomorrow.") from error
            temporary = rate_limited or any(c in message for c in ("500", "503", "UNAVAILABLE"))
            if not temporary:
                raise RuntimeError(f"Gemini API refused the request: {message[:400]}") from error
            if attempt == 3:
                if rate_limited:
                    raise QuotaExceeded(f"Gemini keeps rate-limiting: {message[:300]}") from error
                raise RuntimeError(f"Gemini API unavailable: {message[:400]}") from error
            wait = 15 * (attempt + 1)
            print(f"  Gemini busy or rate-limited, waiting {wait} s...")
            time.sleep(wait)


PROVIDER_FILE = BASE_DIR / "provider_profile.md"


def provider_source() -> dict | None:
    """The service provider's own commitments (NOC, SLAs, support). The tool answers as a managed
    service provider proposing Cisco Catalyst SD-WAN: product capability comes from Cisco documents,
    service commitments from this file. Without the file, service requirements stay "Not verified"."""
    if not PROVIDER_FILE.exists():
        return None
    return {"doc": PROVIDER_FILE.name, "title": "Provider service description",
            "version": "fictional MSP", "page": None, "text": " ".join(PROVIDER_FILE.read_text(encoding="utf-8").split())}


def with_provider(hits: list[dict]) -> list[dict]:
    provider = provider_source()
    return hits + [provider] if provider else hits


def cite(hit: dict) -> str:
    where = f", p. {hit['page']}" if hit.get("page") else ""
    return f"{hit['title']}, {hit['version']}{where}"


def format_sources(hits: list[dict]) -> str:
    return "\n\n".join(f"[{n}] {cite(h)}\n{h['text']}" for n, h in enumerate(hits, start=1))


# ---------- 6. Chat answer ----------

CHAT_PROMPT = """You are a senior pre-sales solutions engineer at a managed service provider,
answering an RFP question for a managed Cisco Catalyst SD-WAN service.

Rules:
- Use ONLY the numbered sources below. Do not use outside knowledge.
- Product capabilities come from the Cisco sources; service commitments (NOC, SLAs, support,
  response times) only from the "Provider service description" source, if present.
- Cite every factual sentence with its source number, e.g. [1] or [2][3].
- If sources disagree, prefer the newer software version and say that versions differ.
- Do not promise more than the sources say: no "without any interruption" or "always" unless a
  source states it in those terms.
- If the sources do not answer the question, reply exactly:
  "Not covered in the provided documentation." and say what is missing.
- Clear, confident RFP style: the direct answer first, then supporting detail. Under 200 words.

Sources:
{sources}

RFP question: {question}

Answer:"""


def answer(client, question: str, hits: list[dict]) -> str:
    prompt = CHAT_PROMPT.format(sources=format_sources(with_provider(hits)), question=question)
    return _generate(client, prompt).text


# ---------- 7. Compliance assessment ----------

class Assessment(BaseModel):
    status: Literal["Compliant", "Partially compliant", "Not compliant", "Not verified"]
    response: str = Field(description="RFP response text, 1-4 sentences, citing sources as [n]")
    evidence: list[int] = Field(description="Numbers of the sources that support the response")
    gaps: str = Field(description="What is missing, conditional or must be confirmed; empty if none")
    confidence: Literal["High", "Medium", "Low"]


ASSESS_PROMPT = """You are a senior pre-sales solutions engineer at a managed service provider,
filling in an RFP compliance matrix for a managed Cisco Catalyst SD-WAN service.
Assess ONE requirement using ONLY the numbered sources.

Where evidence may come from:
- Product capabilities (features, scale, security, certifications, licensing): Cisco sources only.
- Service commitments (NOC, monitoring, SLAs, response and restore times, support, hardware
  replacement): the "Provider service description" source only. Pricing: always "Not verified".

Status rules - apply them strictly:
- "Compliant": the sources explicitly confirm EVERY part of the requirement.
- "Partially compliant": the sources confirm only some parts, or only under conditions
  (a specific licence tier, platform, software release, extra product, or non-default tuning).
- "Not compliant": the sources EXPLICITLY state a limitation, or that it is not supported or
  not offered.
- "Not verified": the sources do not address the requirement. Missing information is NOT
  evidence of non-compliance - never use "Not compliant" just because the sources are silent.

Rules learned from expert review - follow them:
1. A DEFAULT value is not a limitation. If the sources show only a default (e.g. a timer) that
   misses the requirement and do not say it cannot be changed, use "Partially compliant" and
   state in gaps that tuning must be confirmed.
2. A different version of a standard or certification (e.g. FIPS 140-2 when 140-3 is asked) is
   not evidence against: use "Not verified" and name what the sources do state.
3. Scale and performance numbers must come from official specifications or limits. Evidence that
   comes only from a customer case study supports at most "Partially compliant".
4. Numbers in the requirement must be matched by numbers in the sources, otherwise the status
   cannot be "Compliant".
5. Status and gaps must agree: if your gaps say the requirement is not supported or not offered,
   the status is "Not compliant". If the status is "Compliant", gaps are empty or minor.
6. "Every", "all" and "any" in a requirement mean every case: one counter-example in the
   sources means "Not compliant".
7. If sources disagree, prefer the newer software version.

Output:
- "response" is written for the customer, cites sources as [n], 1-4 sentences, and promises
  nothing the sources do not state.
- "gaps" lists what is missing or conditional (licence tier, platform, release, tuning).
- "confidence": High = one source states the requirement directly, including its numbers;
  Medium = evidence is combined from several sources or indirect; Low = weak or no evidence.

Sources:
{sources}

Requirement: {requirement}"""


def assess(client, requirement: str, hits: list[dict]) -> dict:
    from google.genai import types
    config = types.GenerateContentConfig(
        response_mime_type="application/json", response_schema=Assessment, temperature=0
    )
    sources = with_provider(hits)
    prompt = ASSESS_PROMPT.format(sources=format_sources(sources), requirement=requirement)
    response = _generate(client, prompt, config)
    result = response.parsed if isinstance(response.parsed, Assessment) else \
        Assessment.model_validate_json(response.text)
    evidence = sorted({n for n in result.evidence if 1 <= n <= len(sources)})
    return {
        "status": result.status,
        "response": result.response,
        "gaps": result.gaps,
        "confidence": result.confidence,
        "sources": "; ".join(f"[{n}] {cite(sources[n - 1])}" for n in evidence),
    }
