"""Build the search index from the PDFs listed in sources.json.
Run once, and again whenever you add or replace a PDF (and add it to sources.json).

    python ingest.py
"""

from rag import SOURCES_DIR, build_index

if __name__ == "__main__":
    print(f"Reading PDFs from {SOURCES_DIR}")
    stats = build_index()
    print(f"\nDone: {stats['pages']} pages -> {stats['chunks']} chunks saved to index/")
    for doc in stats["documents"]:
        print(f"  {doc['chunks']:5}  {doc['title']} ({doc['version']})")
