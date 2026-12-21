"""Web interface for the SD-WAN RFP Compliance Assistant.

    streamlit run app.py
"""

import os
import time
from pathlib import Path

import pandas as pd
import streamlit as st

from compliance import STATUS_COLORS, read_requirements, run_matrix, summary_table, to_excel
from rag import Index, QuotaExceeded, answer, get_client, load_manifest

st.set_page_config(page_title="SD-WAN RFP Compliance Assistant", layout="wide")
SAMPLE_RFP = Path("samples/sample_rfp.xlsx")


def setting(name: str, default: str | None = None) -> str | None:
    # Locally values come from .env; on Streamlit Cloud from the app's Secrets.
    try:
        return st.secrets[name]
    except Exception:
        return os.getenv(name, default)


MAX_ROWS = int(setting("MAX_ROWS", "30"))       # protects the free Gemini quota on the public demo
DELAY = float(setting("REQUEST_DELAY", "4"))     # seconds between Gemini calls


@st.cache_resource(show_spinner="Loading the knowledge base...")
def setup():
    return get_client(setting("GEMINI_API_KEY")), Index.load()


def color_status(value):
    return f"background-color: #{STATUS_COLORS.get(value, 'FFFFFF')}; font-weight: bold"


def matrix_view(client, index, k):
    left, right = st.columns([3, 2])
    upload = left.file_uploader("RFP requirements (Excel or CSV)", type=["xlsx", "xls", "csv"])
    right.write("")
    if SAMPLE_RFP.exists():
        right.download_button("Download the sample RFP", SAMPLE_RFP.read_bytes(), SAMPLE_RFP.name)
    if upload is None:
        right.caption("No file uploaded - the sample SD-WAN RFP is used.")

    source = upload if upload is not None else (SAMPLE_RFP if SAMPLE_RFP.exists() else None)
    if source is None:
        st.info("Upload a file with a 'Requirement' column.")
        return
    try:
        requirements = read_requirements(source)
    except Exception as error:
        st.error(str(error))
        return

    if len(requirements) > MAX_ROWS:
        st.warning(f"{len(requirements)} requirements found - the demo processes the first {MAX_ROWS}.")
        requirements = requirements.head(MAX_ROWS)
    with st.expander(f"Requirements to assess ({len(requirements)})"):
        st.dataframe(requirements, hide_index=True, width="stretch")

    minutes = len(requirements) * (DELAY + 3) / 60
    if st.button(f"Build compliance matrix (~{minutes:.0f} min)", type="primary"):
        bar = st.progress(0.0, text="Starting...")
        live = st.empty()
        done_rows = []

        def progress(done, total, record):
            done_rows.append(record)
            bar.progress(done / total, text=f"{done}/{total}: {record['ID']} - {record['Status']}")
            live.dataframe(pd.DataFrame(done_rows)[["ID", "Requirement", "Status"]],
                           hide_index=True, width="stretch")

        started = time.time()
        st.session_state["results"] = run_matrix(client, index, requirements, k, DELAY, progress)
        live.empty()
        bar.progress(1.0, text=f"Done in {time.time() - started:.0f} s")

    if "results" not in st.session_state:
        return
    results = st.session_state["results"]
    summary = summary_table(results)
    for col, (_, row) in zip(st.columns(len(summary)), summary.iterrows()):
        col.metric(row["Status"], row["Requirements"], row["Share"], delta_color="off")
    st.dataframe(results.style.map(color_status, subset=["Status"]),
                 hide_index=True, width="stretch", height=520)
    st.download_button("Download compliance matrix (Excel)", to_excel(results),
                       "sdwan_compliance_matrix.xlsx", type="primary")
    if (results["Status"] == "Not processed").any():
        st.warning("Gemini's daily free quota ran out - some requirements were not processed.")


def chat_view(client, index, k):
    question = st.text_area("RFP question", height=100,
                            placeholder="How does the solution keep the control plane available "
                                        "if a controller fails?")
    if not st.button("Answer", type="primary", disabled=not question.strip()):
        return
    with st.spinner("Searching the documentation..."):
        hits = index.search(question.strip(), k)
        try:
            text = answer(client, question.strip(), hits)
        except QuotaExceeded as error:
            st.error(str(error))
            return
    st.markdown(text)
    st.subheader("Sources")
    for n, hit in enumerate(hits, start=1):
        with st.expander(f"[{n}] {hit['title']} ({hit['version']}), page {hit['page']}"):
            st.write(hit["text"])


st.title("SD-WAN RFP Compliance Assistant")
st.caption(
    "Upload RFP requirements and get a compliance matrix: a status, an RFP-ready response and "
    "page-level citations for every line, drawn from public Cisco Catalyst SD-WAN documentation. "
    "Hybrid retrieval (vectors + BM25) and Gemini with structured output."
)

try:
    client, index = setup()
except Exception as error:
    st.error(f"Setup failed: {error}")
    st.stop()

with st.sidebar:
    manifest = load_manifest()
    st.subheader("Knowledge base")
    st.write(f"{len(manifest)} documents, {len(index.chunks):,} chunks")
    for doc in manifest:
        st.markdown(f"- [{doc['title']}]({doc['url']}) - {doc['version']}")
    k = st.slider("Sources per requirement", 4, 12, 6)
    st.caption(f"Public demo limit: {MAX_ROWS} requirements per run.")

matrix_tab, chat_tab = st.tabs(["Compliance matrix", "Ask a question"])
with matrix_tab:
    matrix_view(client, index, k)
with chat_tab:
    chat_view(client, index, k)
