"""
RFP compliance matrix: requirements in (Excel or CSV), formatted Excel out.

    python compliance.py samples/sample_rfp.xlsx
    python compliance.py my_rfp.xlsx --limit 10 --delay 4 -o my_rfp_answers.xlsx

The input needs a column with the requirement text (named e.g. "Requirement", "Question",
"Description"). Optional columns that are carried over: ID, Category, Priority, Expected status.
"""

import argparse
import io
import re
import time
from pathlib import Path

import pandas as pd
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from rag import Index, QuotaExceeded, assess, get_client, load_manifest

STATUSES = ["Compliant", "Partially compliant", "Not compliant", "Not verified"]
STATUS_COLORS = {
    "Compliant": "C6EFCE",
    "Partially compliant": "FFEB9C",
    "Not compliant": "FFC7CE",
    "Not verified": "D9D9D9",
    "Not processed": "FFFFFF",
    "Error": "F4B084",
}
ID_NAME = re.compile(r"(^|\b)(id|ref|no|nr|#)(\b|$)", re.I)


# ---------- Input ----------

def _find_column(columns, keywords, exclude=None):
    for keyword in keywords:
        for column in columns:
            name = column.lower()
            if keyword in name and not (exclude and exclude.search(column)):
                return column
    return None


def _text(column: pd.Series) -> pd.Series:
    """Any column (numbers, blanks, text) as clean text. Works with pandas 2 and 3."""
    return column.astype("string").fillna("").str.strip()


def read_requirements(file) -> pd.DataFrame:
    """Accepts a file path or an uploaded file object (Streamlit)."""
    name = str(getattr(file, "name", file)).lower()
    raw = pd.read_csv(file) if name.endswith(".csv") else pd.read_excel(file)
    raw.columns = [str(c).strip() for c in raw.columns]

    text_col = _find_column(raw.columns, ["requirement", "question", "description", "text"], ID_NAME)
    if text_col is None:
        raise ValueError("No requirement column found. Name one column 'Requirement' or 'Question'.")
    id_col = next((c for c in raw.columns if ID_NAME.search(c)), None)

    out = pd.DataFrame()
    out["ID"] = _text(raw[id_col]) if id_col else [f"R{i + 1:03d}" for i in range(len(raw))]
    for label, keywords in [("Category", ["category", "section", "area"]), ("Priority", ["priority", "mandatory"])]:
        column = _find_column(raw.columns, keywords)
        if column and column != text_col:
            out[label] = _text(raw[column])
    out["Requirement"] = _text(raw[text_col])
    expected = _find_column(raw.columns, ["expected"])
    if expected:
        out["Expected status"] = _text(raw[expected])
    return out[out["Requirement"] != ""].reset_index(drop=True)


# ---------- Run ----------

def run_matrix(client, index: Index, requirements: pd.DataFrame, k: int = 6,
               delay: float = 4.0, on_progress=None) -> pd.DataFrame:
    """Assess every requirement. Stops cleanly when the Gemini daily quota runs out."""
    rows, quota_hit = [], False
    total = len(requirements)
    for i, row in requirements.iterrows():
        record = row.to_dict()
        if quota_hit:
            record.update(Status="Not processed", Response="", **{"Gaps / caveats": "Gemini daily quota reached"},
                          Confidence="", Sources="")
        else:
            try:
                hits = index.search(row["Requirement"], k)
                result = assess(client, row["Requirement"], hits)
                record.update(Status=result["status"], Response=result["response"],
                              **{"Gaps / caveats": result["gaps"]}, Confidence=result["confidence"],
                              Sources=result["sources"])
            except QuotaExceeded as error:
                quota_hit = True
                record.update(Status="Not processed", Response="", **{"Gaps / caveats": str(error)},
                              Confidence="", Sources="")
            except Exception as error:  # one bad row must not kill the whole matrix
                record.update(Status="Error", Response="", **{"Gaps / caveats": str(error)[:300]},
                              Confidence="", Sources="")
        rows.append(record)
        if on_progress:
            on_progress(i + 1, total, record)
        if not quota_hit and i + 1 < total:
            time.sleep(delay)  # stay under the free-tier requests-per-minute limit
    columns = [c for c in ["ID", "Category", "Priority", "Requirement", "Status", "Response",
                           "Gaps / caveats", "Confidence", "Sources", "Expected status"]
               if c in rows[0]] if rows else []
    return pd.DataFrame(rows)[columns]


# ---------- Output ----------

WIDTHS = {"ID": 10, "Category": 16, "Priority": 12, "Requirement": 50, "Status": 20,
          "Response": 70, "Gaps / caveats": 40, "Confidence": 12, "Sources": 45, "Expected status": 18}


def summary_table(results: pd.DataFrame) -> pd.DataFrame:
    counts = results["Status"].value_counts()
    order = STATUSES + [s for s in counts.index if s not in STATUSES]
    table = pd.DataFrame({"Status": order, "Requirements": [int(counts.get(s, 0)) for s in order]})
    table["Share"] = (table["Requirements"] / max(len(results), 1)).map("{:.0%}".format)
    return table[table["Requirements"] > 0]


def to_excel(results: pd.DataFrame) -> bytes:
    buffer = io.BytesIO()
    knowledge_base = pd.DataFrame(load_manifest())[["title", "version", "url"]]
    knowledge_base.columns = ["Document", "Version", "Source URL"]
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        results.to_excel(writer, sheet_name="Compliance matrix", index=False)
        summary_table(results).to_excel(writer, sheet_name="Summary", index=False)
        knowledge_base.to_excel(writer, sheet_name="Knowledge base", index=False)

        header_fill = PatternFill("solid", fgColor="1F3864")
        for sheet in writer.book.worksheets:
            for cell in sheet[1]:
                cell.font = Font(bold=True, color="FFFFFF")
                cell.fill = header_fill
                cell.alignment = Alignment(vertical="center", wrap_text=True)
            sheet.freeze_panes = "A2"
            for col, cell in enumerate(sheet[1], start=1):
                width = WIDTHS.get(cell.value, 60 if cell.value == "Source URL" else 22)
                sheet.column_dimensions[get_column_letter(col)].width = width

        matrix = writer.book["Compliance matrix"]
        matrix.auto_filter.ref = matrix.dimensions
        status_col = list(results.columns).index("Status") + 1
        for row in matrix.iter_rows(min_row=2):
            for cell in row:
                cell.alignment = Alignment(vertical="top", wrap_text=True)
            status = row[status_col - 1]
            status.fill = PatternFill("solid", fgColor=STATUS_COLORS.get(status.value, "FFFFFF"))
            status.font = Font(bold=True)
    return buffer.getvalue()


def main():
    parser = argparse.ArgumentParser(description="Build an RFP compliance matrix.")
    parser.add_argument("input", help="Excel or CSV file with requirements")
    parser.add_argument("-o", "--output", help="output .xlsx (default: <input>_compliance.xlsx)")
    parser.add_argument("--limit", type=int, help="only the first N requirements")
    parser.add_argument("--delay", type=float, default=4.0, help="seconds between Gemini calls")
    parser.add_argument("-k", type=int, default=6, help="sources retrieved per requirement")
    args = parser.parse_args()

    requirements = read_requirements(args.input)
    if args.limit:
        requirements = requirements.head(args.limit)
    print(f"{len(requirements)} requirements. Loading index...")
    index, client = Index.load(), get_client()

    def progress(done, total, record):
        print(f"  [{done}/{total}] {record['ID']}: {record['Status']}")

    results = run_matrix(client, index, requirements, args.k, args.delay, progress)
    output = Path(args.output or Path(args.input).with_name(Path(args.input).stem + "_compliance.xlsx"))
    output.write_bytes(to_excel(results))
    print(summary_table(results).to_string(index=False))
    print(f"Saved {output}")


if __name__ == "__main__":
    main()
