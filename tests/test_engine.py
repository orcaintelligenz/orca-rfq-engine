import json
import unittest
from io import BytesIO
from pathlib import Path
from openpyxl import Workbook
from orca_rfq.intake import extract_document
from orca_rfq.quote_parse import parse_quote
from orca_rfq.costing import calculate_cost
from orca_rfq.draft_verification import verified_draft

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"

class EngineTests(unittest.TestCase):
    def test_csv(self):
        result = extract_document((EXAMPLES/"rfq.csv").read_bytes(), "rfq.csv")
        self.assertEqual(result["lines"][0]["requested_part_number"], "DEMO-001")
        self.assertEqual(result["lines"][0]["immediate_quantity"], "20")
    def test_xlsx(self):
        book = Workbook()
        book.active.append(["Part number", "Description", "Quantity", "UOM"])
        book.active.append(["DEMO-002", "Steel nut", 5, "each"])
        raw = BytesIO()
        book.save(raw)
        result = extract_document(raw.getvalue(), "demo.xlsx")
        self.assertEqual(result["lines"][0]["requested_part_number"], "DEMO-002")
    def test_quote(self):
        result = parse_quote((EXAMPLES/"quote.csv").read_bytes(), "quote.csv", "DEMO-001")
        self.assertEqual(result["fields"]["price"], "12")
    def test_cost(self):
        result = calculate_cost(json.loads((EXAMPLES/"cost.json").read_text()))
        self.assertEqual(result["goods_total"], "1000.00")
        self.assertEqual(result["selling_total_ex_tax"], "1200.00")
    def test_invalid_cost(self):
        payload = json.loads((EXAMPLES/"cost.json").read_text())
        payload["price"] = "-1"
        with self.assertRaises(ValueError):
            calculate_cost(payload)
    def test_draft_rejects_unverified(self):
        self.assertFalse(verified_draft({}, [], {}))
    def test_unsupported_extension(self):
        with self.assertRaises(ValueError):
            extract_document(b"demo", "demo.exe")
