"""
Measure how often the assistant picks the same status as a human expert.

1. Open samples/sample_rfp.xlsx and fill the "Expected status" column yourself
   (Compliant / Partially compliant / Not compliant / Not verified).
2. python compliance.py samples/sample_rfp.xlsx
3. python evaluate.py samples/sample_rfp_compliance.xlsx

Writes eval_report.md with accuracy, a confusion table and every disagreement.
"""

import sys
from pathlib import Path

import pandas as pd

from compliance import STATUSES

ALIASES = {
    "yes": "Compliant", "y": "Compliant", "compliant": "Compliant", "c": "Compliant",
    "partial": "Partially compliant", "partially": "Partially compliant", "p": "Partially compliant",
    "partially compliant": "Partially compliant",
    "no": "Not compliant", "n": "Not compliant", "not compliant": "Not compliant", "nc": "Not compliant",
    "not verified": "Not verified", "nv": "Not verified", "unknown": "Not verified",
}


def normalise(value) -> str:
    return ALIASES.get(str(value).strip().lower(), "") if pd.notna(value) else ""


def markdown_table(table: pd.DataFrame) -> str:
    header = "| Expected \\ Assessed | " + " | ".join(table.columns) + " |"
    rule = "|---" * (len(table.columns) + 1) + "|"
    rows = [f"| {name} | " + " | ".join(str(v) for v in values) + " |" for name, values in table.iterrows()]
    return "\n".join([header, rule] + rows)


def main(path: str):
    results = pd.read_excel(path, sheet_name="Compliance matrix")
    if "Expected status" not in results.columns:
        sys.exit("No 'Expected status' column. Fill it in the input file and run compliance.py again.")
    results["Expected"] = results["Expected status"].map(normalise)
    scored = results[(results["Expected"] != "") & results["Status"].isin(STATUSES)].copy()
    if scored.empty:
        sys.exit("No rows with both an expected and an assessed status.")

    scored["Match"] = scored["Expected"] == scored["Status"]
    accuracy = scored["Match"].mean()
    # A false "Compliant" is the costly mistake in a real bid: it promises what the product cannot do.
    false_compliant = scored[(scored["Status"] == "Compliant") & (scored["Expected"] != "Compliant")]
    confusion = pd.crosstab(scored["Expected"], scored["Status"], rownames=["Expected"], colnames=["Assessed"])

    lines = [
        f"# Evaluation: {Path(path).name}", "",
        f"- Requirements scored: {len(scored)}",
        f"- Status accuracy: {accuracy:.0%} ({scored['Match'].sum()}/{len(scored)})",
        f"- Over-claims (assessed Compliant, expert disagrees): {len(false_compliant)}", "",
        "## Confusion table (rows = expert, columns = assistant)", "",
        "CONFUSION", "",
        "## Disagreements", "",
    ]
    for _, row in scored[~scored["Match"]].iterrows():
        lines += [f"**{row['ID']}** - expected *{row['Expected']}*, got *{row['Status']}*  ",
                  f"{row['Requirement']}  ", f"> {row['Response']}", ""]
    report = "\n".join(lines).replace("CONFUSION", markdown_table(confusion))
    Path("eval_report.md").write_text(report, encoding="utf-8")
    print(report)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "samples/sample_rfp_compliance.xlsx")
