"""Integration checks with isolated temporary upload storage."""

import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
temporary = tempfile.TemporaryDirectory()
os.environ["APP_STATE_DIR"] = temporary.name
from backend.main import app
from fastapi.testclient import TestClient


class WorkspaceTests(unittest.TestCase):
    def test_rag_contract_and_invalid_citation(self):
        import asyncio

        import httpx
        from backend import rag
        from backend.schemas import Ask

        request = Ask(
            question="plastic depreciation", user={"id": "CU-11738", "role": "customer"}
        )
        evidence = [{"source": "policy.txt", "locator": "paragraph 1", "text": "40%"}]
        real_client = httpx.AsyncClient
        for citation, valid in [
            ("policy.txt, paragraph 1", True),
            ("invented.pdf, page 99", False),
        ]:
            transport = httpx.MockTransport(
                lambda req, citation=citation: httpx.Response(
                    200,
                    json={
                        "answer": "The document states 40%.",
                        "value": "40%",
                        "sources": [citation],
                        "refused": False,
                    },
                )
            )
            with (
                patch.object(rag, "RAG_URL", "https://rag.example/answer"),
                patch.object(
                    rag.httpx,
                    "AsyncClient",
                    side_effect=lambda transport=transport, **kwargs: real_client(
                        transport=transport, **kwargs
                    ),
                ),
            ):
                if valid:
                    result = asyncio.run(rag.answer(request, evidence))
                    self.assertEqual(result.value, "40%")
                else:
                    with self.assertRaises(ValueError):
                        asyncio.run(rag.answer(request, evidence))

    def setUp(self):
        self.client = TestClient(app)
        self.owner = {"X-User-ID": "CU-11738"}

    def upload(
        self,
        filename="policy.txt",
        text=b"Plastic depreciation is forty percent under this sample policy.",
    ):
        return self.client.post(
            "/api/documents", headers=self.owner, files={"file": (filename, text)}
        )

    def ask(self, question, user_id="CU-11738"):
        return self.client.post(
            "/ask",
            json={"question": question, "user": {"id": user_id, "role": "customer"}},
        )

    def test_upload_search_preview_delete_and_owner_isolation(self):
        response = self.upload()
        self.assertEqual(response.status_code, 201)
        doc = response.json()
        self.assertEqual(doc["status"], "ready")
        self.assertEqual(
            self.client.get(
                "/api/documents/" + doc["id"], headers={"X-User-ID": "CU-10011"}
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.delete(
                "/api/documents/" + doc["id"], headers={"X-User-ID": "CU-10011"}
            ).status_code,
            404,
        )
        reply = self.ask("What is plastic depreciation?").json()
        self.assertEqual(reply["mode"], "excerpts")
        self.assertTrue(reply["evidence"])
        self.assertFalse(
            self.ask("What is plastic depreciation?", "CU-10011").json()["evidence"]
        )
        self.assertEqual(
            self.client.delete(
                "/api/documents/" + doc["id"], headers=self.owner
            ).status_code,
            204,
        )
        self.assertEqual(
            self.client.get(
                "/api/documents/" + doc["id"], headers=self.owner
            ).status_code,
            404,
        )

    def test_failed_parser_does_not_break_health(self):
        result = self.upload("broken.pdf", b"not a pdf").json()
        self.assertEqual(result["status"], "failed")
        self.assertEqual(self.client.get("/health").status_code, 200)

    def test_upload_restrictions(self):
        self.assertEqual(self.upload("file.exe").status_code, 415)
        self.assertEqual(self.upload(text=b"").status_code, 413)
        self.assertEqual(
            self.upload(text=b"x" * (10 * 1024 * 1024 + 1)).status_code, 413
        )

    def test_claim_status_and_unauthorized_claim(self):
        own = self.ask("What is the status of CL-26-0001184?")
        self.assertEqual(own.status_code, 200)
        self.assertEqual(own.json()["value"], "settled")
        denied = self.ask("What is the status of CL-26-0001184?", "CU-10011").json()
        self.assertTrue(denied["refused"])
        self.assertIsNone(denied["value"])

    def test_data_explorer_tables_and_pagination(self):
        tables = self.client.get("/api/data/tables", headers={"X-User-ID": "ST-003"})
        self.assertEqual(tables.status_code, 200)
        self.assertIn("claims", [item["name"] for item in tables.json()["tables"]])
        page = self.client.get(
            "/api/data/claims?offset=0&limit=100", headers={"X-User-ID": "ST-003"}
        )
        self.assertEqual(page.status_code, 200)
        self.assertEqual(len(page.json()["rows"]), 100)
        self.assertTrue(page.json()["has_more"])
        next_page = self.client.get(
            "/api/data/claims?offset=100&limit=100", headers={"X-User-ID": "ST-003"}
        )
        self.assertEqual(next_page.status_code, 200)
        self.assertNotEqual(page.json()["rows"][0], next_page.json()["rows"][0])
        self.assertEqual(
            self.client.get(
                "/api/data/tables", headers={"X-User-ID": "CU-11738"}
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.get(
                "/api/data/claims?offset=0&limit=50",
                headers={"X-User-ID": "ST-003"},
            ).status_code,
            400,
        )

    def test_rag_failure_falls_back_to_evidence(self):
        self.upload()
        with (
            patch("backend.main.RAG_URL", "https://invalid.example"),
            patch("backend.rag.answer", side_effect=RuntimeError("offline")),
        ):
            result = self.ask("plastic depreciation").json()
        self.assertEqual(result["mode"], "excerpts")
        self.assertTrue(result["evidence"])

    def test_refusal(self):
        self.assertTrue(self.ask("Please approve my claim").json()["refused"])

    def test_word_and_excel(self):
        from docx import Document
        from openpyxl import Workbook

        word = Document()
        word.add_paragraph("Policy reporting deadline is 48 hours.")
        data = io.BytesIO()
        word.save(data)
        self.assertEqual(
            self.upload("policy.docx", data.getvalue()).json()["status"], "ready"
        )
        book = Workbook()
        book.active.append(["Material", "Rate"])
        book.active.append(["Plastic", 40])
        data = io.BytesIO()
        book.save(data)
        self.assertEqual(
            self.upload("rates.xlsx", data.getvalue()).json()["status"], "ready"
        )
        book.active.append(["Formula", "=1+1"])
        data = io.BytesIO()
        book.save(data)
        self.assertEqual(
            self.upload("formulas.xlsx", data.getvalue()).json()["status"], "failed"
        )

    def test_real_policy_pdf(self):
        path = (
            Path(__file__).resolve().parents[2]
            / "data/documents/01_Policy_Wording_Private_Car_v4.pdf"
        )
        result = self.upload(path.name, path.read_bytes()).json()
        self.assertEqual(result["status"], "ready")
        self.assertTrue(result["blocks"])
        self.assertTrue(result["blocks"][0]["locator"].startswith("page "))

    def test_multipage_routes(self):
        self.assertIn('data-page="chat"', self.client.get("/").text)
        self.assertIn('data-page="documents"', self.client.get("/documents").text)
        self.assertIn('data-page="data"', self.client.get("/data").text)

    def test_image_ocr(self):
        from backend.config import tesseract_path
        from PIL import Image, ImageDraw, ImageFont

        if not tesseract_path():
            self.skipTest("Tesseract is not installed")
        image = Image.new("RGB", (1100, 160), "white")
        ImageDraw.Draw(image).text(
            (25, 40),
            "CLAIM STATUS SETTLED",
            fill="black",
            font=ImageFont.load_default(size=45),
        )
        data = io.BytesIO()
        image.save(data, format="PNG")
        result = self.upload("scan.png", data.getvalue()).json()
        self.assertEqual(result["status"], "ready")
        self.assertIn("SETTLED", result["blocks"][0]["text"])


if __name__ == "__main__":
    try:
        unittest.main()
    finally:
        temporary.cleanup()
