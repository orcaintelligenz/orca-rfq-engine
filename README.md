# Orca RFQ Engine — Community Edition

Reusable Python modules for industrial request-for-quotation workflows. Extracted from an authorized private Orca RFQ application as a standalone, general-purpose subset. This is not the production system or a full source clone.

## Features

- Map explicitly labelled RFQ lines from CSV, TSV, XLS, XLSX, text and EML; retain PDF/image evidence for human review.
- Suggest fastener categories and check technical fields; route lines against caller-supplied supplier eligibility.
- Parse structured supplier quotations, compare eligible offers and calculate transparent INR landed-cost and selling-price estimates.
- Export saved costing evidence as XLSX and verify expected draft email fields without sending anything.

## Quick start

Requires Python 3.10+.

```bash
python -m venv .venv
# Activate the environment for your OS, then:
pip install .
python -m orca_rfq intake examples/rfq.csv
python -m orca_rfq quote examples/quote.csv DEMO-001
python -m orca_rfq cost examples/cost.json
python -m unittest discover -s tests -v
```

The CLI emits JSON; attachment bytes are represented by size and SHA-256 rather than printed. The Python API retains evidence bytes, so treat returned data as confidential. All examples are synthetic.

## Scope and limitations

This early community release is for local evaluation and human-reviewed workflows. It does not include OCR execution, live supplier search, email sending, databases, cloud deployment or client-specific adapters/configuration. Image-only files require separate OCR and review. The costing module uses caller-supplied exchange and tax rates, not live rates or tax advice. Costing workbook export expects caller-provided record objects. Process untrusted documents in an isolated environment with resource limits. No external network services are required by the engine.

## Contributing

Report reproducible issues with synthetic inputs; never submit real RFQs, credentials, customer or supplier records. Contributions should include tests for any changed behavior.

Maintained by Orca Intelligenz.
