# Data Sources Search Log

| Field | Value |
|---|---|
| Purpose | Find a public data set of pharmaceutical controlled documents (SOPs with revisions and lifecycle status) with questions and known answers, to test CognifyAI |
| Searches | 13 November 2026 (Kaggle, 18 queries; an earlier project search, not published) and 24 November 2026 (web, Kaggle and Hugging Face; this file) |
| Decision | No suitable public data set exists. Public FDA data is real but answers different questions. A synthetic controlled-document set was built from a frozen design specification (`DESIGN_SPEC.md`) |

## 1 What the test needs

1. Controlled documents in the form a plant uses: procedure text with numbered steps, limits and tables.
2. Several revisions of the same document, each with a lifecycle status (Effective, Superseded, Draft, Retired), so that
   the effective-revision rule can be tested.
3. Known answers for each test question, fixed before the system is run, including questions that must be refused or
   abstained from.
4. A licence that allows research use and publication of the results.

## 2 What was found

| Source | What it contains | Why it does not fit |
|---|---|---|
| FDA Inspection Observations (FY2023 to FY2025) | Counts of Form 483 citations by regulation section | Real and useful as context (an earlier project evaluation), but it counts citations; it holds no procedure text and no revisions |
| openFDA drug recalls | Recall records (product, reason, classification) | Event records, not controlled documents |
| FDA warning letters and guidance; 21 CFR Part 211 | Regulator text | Public requirements, not a site's own SOPs; no lifecycle chain |
| Hugging Face `Jaymax/FDA_Pharmaceuticals_FAQ` | Question and answer pairs drawn from FDA material | FDA text again; no site procedures, no revisions |
| Hugging Face `amazon/sop-bench` (CC BY-NC 4.0) | One SOP per domain (healthcare, logistics, finance, aviation, support and others) with tools and test cases for agent tool use | Closest public SOP set, but no GMP manufacturing domain and no revision history or lifecycle status |
| Kaggle `Big Data - Biopharmaceutical manufacturing` | Simulated penicillin fermentation time series (IndPenSim) | Process sensor data, not documents |
| Kaggle `Pharma sales data` | Sales transactions | Unrelated |
| Commercial SOP template shops | Paid template SOPs | Copyrighted, sold per document; no lifecycle chains or test questions |
| Real plant SOPs | The real target | Confidential to each company; never published |

On 13 November 2026, 18 Kaggle searches found no procedure or controlled-document data set, only a copy of the FDA
recall data.

## 3 Consequence

The evaluation uses a synthetic controlled-document set for an invented oral solid dose site, "Synthetic Site G". Every
value and every trap is fixed in `DESIGN_SPEC.md` before any run, the questions and their expected outcomes are fixed in
`questions/question_bank.json`, and every document carries the line `SYNTHETIC — FOR RESEARCH AND EVALUATION ONLY`.
The public FDA data remains the context for what inspectors cite most often (it was used in an earlier project
evaluation).

## 4 Limitations of this choice

- The documents were drafted with AI assistance from the specification and checked against it (with AI-assisted review) and by the
  application's own header parser. No pharmaceutical subject-matter expert has reviewed them.
- Synthetic documents are cleaner and more consistent than real ones. Results on them are not estimates for a real site.
