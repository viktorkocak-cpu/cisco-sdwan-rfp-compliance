# Návod: spustenie v2 na Windows

Všetko v termináli (PowerShell) v priečinku projektu:

```
cd "C:\Users\Viktor\Desktop\CISCO SDWAN\sdwan-rfp-compliance"
```

## 1. Prostredie (raz)

```
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

`.env` je už pripravený: kľúč je skopírovaný zo starého projektu a `SOURCES_DIR=../sources` ukazuje na priečinok s PDF.

## 2. Index (raz, a znova po každej zmene PDF)

```
python ingest.py
```

Trvá niekoľko minút. Na konci vypíše počet chunkov pre každý dokument (spolu okolo 5 800).

## 3. Rýchly test na 3 požiadavkách

```
python compliance.py samples/sample_rfp.xlsx --limit 3
```

Výsledok: `samples/sample_rfp_compliance.xlsx`.

## 4. Aplikácia

```
streamlit run app.py
```

## 5. Vyhodnotenie

1. V `samples/sample_rfp.xlsx` vyplňte stĺpec **Expected status** podľa seba
   (Compliant / Partially compliant / Not compliant / Not verified).
2. `python compliance.py samples/sample_rfp.xlsx` (30 požiadaviek, asi 4 minúty)
3. `python evaluate.py samples/sample_rfp_compliance.xlsx` → `eval_report.md`

## 6. GitHub

1. Na github.com vytvorte prázdne repo `cisco-sdwan-rfp-compliance` (Public, bez README).
2. V priečinku projektu:

```
git init
git add .
git status
```

V `git status` NESMIE byť `.env` ani žiadne PDF. Ak je, zastavte sa.

```
git commit -m "SD-WAN RFP Compliance Assistant v2"
git branch -M main
git remote add origin https://github.com/viktorkocak-cpu/cisco-sdwan-rfp-compliance.git
git push -u origin main
```

## 7. Streamlit Cloud

1. share.streamlit.io → Create app → repo `cisco-sdwan-rfp-compliance`, súbor `app.py`.
2. Advanced settings → Secrets:

```
GEMINI_API_KEY = "váš-kľúč"
CHAT_MODEL = "gemini-3.5-flash-lite"
MAX_ROWS = "30"
```

3. Deploy. Prvé spustenie trvá dlhšie (sťahuje sa embedding model).

## 8. Staré repo

V README starého repa hore pridajte: „v2 is here: <odkaz>“. Potom v Settings → Archive this repository.
Odkazy v CV a na LinkedIne prepnite na v2.
