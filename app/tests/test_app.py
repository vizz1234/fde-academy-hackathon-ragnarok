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
            ("policy.txt, clause C3", True),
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
        response = self.upload(
            text=b"Zebrawood xylophone coverage is forty percent under this sample policy."
        )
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
        reply = self.ask("What is zebrawood xylophone coverage?").json()
        self.assertEqual(reply["mode"], "excerpts")
        self.assertTrue(any(e["source"] == "policy.txt" for e in reply["evidence"]))
        other_evidence = self.ask(
            "What is zebrawood xylophone coverage?", "CU-10011"
        ).json()["evidence"]
        self.assertFalse(any(e["source"] == "policy.txt" for e in other_evidence))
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

    def test_builtin_corpus_indexed_and_role_scoped(self):
        reply = self.ask("What is the depreciation on plastic parts?").json()
        self.assertEqual(reply["mode"], "excerpts")
        self.assertTrue(reply["evidence"])
        self.assertTrue(any(e["source"].endswith(".pdf") for e in reply["evidence"]))

        cust_docs = self.client.get("/api/corpus", headers=self.owner).json()
        staff_docs = self.client.get(
            "/api/corpus", headers={"X-User-ID": "ST-003"}
        ).json()
        mgr_docs = self.client.get(
            "/api/corpus",
            headers={"X-User-ID": "ST-031", "X-User-Role": "claims_manager"},
        ).json()
        self.assertTrue(cust_docs)
        self.assertTrue(all(d["access_level"] == "public" for d in cust_docs))
        self.assertGreater(len(staff_docs), len(cust_docs))
        self.assertTrue(
            any("SIU" in d["name"] for d in mgr_docs)
        )
        self.assertFalse(
            any("SIU" in d["name"] for d in cust_docs)
        )
        self.assertFalse(
            any("SIU" in d["name"] for d in staff_docs)
        )

    def test_safe_database_services_and_rbac(self):
        from backend import claims
        from backend.schemas import User

        cust = User(id="CU-11738", role="customer")
        other_cust = User(id="CU-10011", role="customer")
        exec_user = User(id="ST-003", role="claims_executive")
        mgr_user = User(id="ST-031", role="claims_manager")

        waiting = claims.count_waiting_for_manager(exec_user)
        self.assertGreater(waiting, 0)
        pune_settled = claims.count_settled_by_city("Pune", exec_user)
        self.assertGreater(pune_settled, 0)
        with self.assertRaises(PermissionError):
            claims.count_waiting_for_manager(cust)

        own_detail = claims.get_claim_with_policy("CL-26-0001184", cust)
        self.assertIsNotNone(own_detail)
        self.assertNotIn("fraud_flag", own_detail)
        self.assertIsNone(claims.get_claim_with_policy("CL-26-0001184", other_cust))

        exec_detail = claims.get_claim_with_policy("CL-26-0001184", exec_user)
        self.assertTrue(exec_detail["customer_phone"].startswith("••••"))
        self.assertTrue(exec_detail["registration_no"].startswith("••••"))
        self.assertNotIn("fraud_flag", exec_detail)

        mgr_detail = claims.get_claim_with_policy("CL-26-0001184", mgr_user)
        self.assertIn("fraud_flag", mgr_detail)
        self.assertFalse(mgr_detail["customer_phone"].startswith("••••"))

        items = claims.get_claim_items("CL-26-0001184", cust)
        self.assertTrue(items)
        self.assertIsNone(claims.get_claim_items("CL-26-0001184", other_cust))

        staff_list = claims.get_approval_authority(user=exec_user)
        self.assertTrue(staff_list)
        self.assertTrue(staff_list[0]["email"].startswith("••••@"))
        with self.assertRaises(PermissionError):
            claims.get_approval_authority(user=cust)

        self.assertIsNotNone(claims.get_garage("G-101"))
        self.assertIsNotNone(claims.get_customer_policies_and_claims("CU-11738", cust))
        self.assertIsNone(
            claims.get_customer_policies_and_claims("CU-11738", other_cust)
        )
        spg = claims.get_surveys_payments_grievances(claim_id="CL-26-0001184", user=cust)
        self.assertIn("payments", spg)

        staff_waiting = self.client.post(
            "/ask",
            json={
                "question": "How many claims are waiting for manager review?",
                "user": {"id": "ST-003", "role": "claims_executive"},
            },
        ).json()
        self.assertEqual(staff_waiting["value"], str(waiting))
        self.assertFalse(staff_waiting["refused"])

        cust_waiting = self.ask("How many claims are waiting for manager review?").json()
        self.assertTrue(cust_waiting["refused"])

        pune_reply = self.client.post(
            "/ask",
            json={
                "question": "How many settled claims in Pune?",
                "user": {"id": "ST-003", "role": "claims_executive"},
            },
        ).json()
        self.assertEqual(pune_reply["value"], str(pune_settled))

        items_reply = self.ask("List the items on CL-26-0001184").json()
        self.assertEqual(items_reply["mode"], "database")
        self.assertEqual(items_reply["value"], str(len(items)))

    def test_deterministic_claim_calculator(self):
        from backend import calculator, claims
        from backend.schemas import User

        exec_user = User(id="ST-003", role="claims_executive")
        calc_4802 = calculator.calculate_claim("CL-26-0004802", exec_user)
        self.assertEqual(calc_4802["wording_version"], "v4")
        self.assertEqual(calc_4802["payable_amount"], 35970)

        calc_3859 = calculator.calculate_claim("CL-26-0003859", exec_user)
        self.assertEqual(calc_3859["wording_version"], "v3")
        self.assertEqual(calc_3859["payable_amount"], 13400)

        # Verify against 50 settled claims in the database
        with claims._connect() as db:
            settled = db.execute(
                "SELECT claim_no, payable_amount FROM claims "
                "WHERE status = 'settled' LIMIT 50"
            ).fetchall()
        matched = sum(
            1
            for row in settled
            if calculator.calculate_claim(row["claim_no"], exec_user)["payable_amount"]
            == row["payable_amount"]
        )
        self.assertGreaterEqual(matched, 45)

        # Verify v5 consumables cap and wording resolution
        self.assertEqual(calculator.resolve_wording_version("2026-09-30"), "v3")
        self.assertEqual(calculator.resolve_wording_version("2026-10-01"), "v4")
        self.assertEqual(calculator.resolve_wording_version("2026-12-15"), "v5")

        # Verify /ask endpoint returns exact payable amount & clause source
        reply = self.client.post(
            "/ask",
            json={
                "question": "Work out the payable amount on claim CL-26-0004802 under the policy terms.",
                "user": {"id": "ST-003", "role": "claims_executive"},
            },
        ).json()
        self.assertEqual(reply["mode"], "calculator")
        self.assertEqual(reply["value"], "35970")
        self.assertTrue(
            any("01_Policy_Wording_Private_Car_v4.pdf" in s for s in reply["sources"])
        )

    def test_missing_media_cases(self):
        import wave

        from backend import corpus

        # 1. WAV upload
        wav_buf = io.BytesIO()
        with wave.open(wav_buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(8000)
            w.writeframes(b"\x00\x00" * 800)
        async def fake_transcript(path):
            return "claim intimation was made on the same day"

        # Audio is transcribed by the voice layer's speech service; here it is replaced so no network is used.
        with patch("voice_ai.transcribe_file.transcribe_file", fake_transcript):
            wav_res = self.upload("sample.wav", wav_buf.getvalue()).json()
        self.assertEqual(wav_res["status"], "ready")
        self.assertTrue(wav_res["blocks"][0]["locator"].startswith("audio 1"))

        # 2. Built-in corpus handles tracked changes, formulas/hidden sheets, WAV, SIU, and unreadable PDF
        mgr_docs = {
            d["name"]: d
            for d in self.client.get(
                "/api/corpus",
                headers={"X-User-ID": "ST-031", "X-User-Role": "claims_manager"},
            ).json()
        }
        self.assertEqual(
            mgr_docs["25_Claims_Desk_SOP_v2.4_under_review.docx"]["status"], "ready"
        )
        self.assertEqual(mgr_docs["26_Labour_Rate_Card_2026.xlsx"]["status"], "ready")
        self.assertEqual(mgr_docs["helpline_recording_0412.wav"]["status"], "ready")
        self.assertEqual(mgr_docs["23_SIU_Case_Summaries_Nov2026.pdf"]["status"], "ready")
        self.assertEqual(mgr_docs["22_Garage_Audit_G-114_Nov2026.pdf"]["status"], "failed")

        # 3. SIU search is manager-only
        siu_mgr = corpus.search("SIU case summaries November 2026", "claims_manager")
        siu_exec = corpus.search("SIU case summaries November 2026", "claims_executive")
        self.assertTrue(
            any("23_SIU_Case_Summaries_Nov2026.pdf" in h["source"] for h in siu_mgr)
        )
        self.assertFalse(
            any("23_SIU_Case_Summaries_Nov2026.pdf" in h["source"] for h in siu_exec)
        )

    def test_conversation_memory_followup(self):
        first = self.client.post(
            "/ask",
            json={
                "question": "Work out the payable amount on claim CL-26-0004802.",
                "user": {"id": "ST-003", "role": "claims_executive"},
                "conversation_id": "conv-1",
            },
        ).json()
        self.assertEqual(first["value"], "35970")

        what_if = self.client.post(
            "/ask",
            json={
                "question": "What if it had Nil Depreciation?",
                "user": {"id": "ST-003", "role": "claims_executive"},
                "conversation_id": "conv-1",
            },
        ).json()
        self.assertEqual(what_if["mode"], "calculator")
        self.assertGreater(int(what_if["value"]), 35970)

        approver = self.client.post(
            "/ask",
            json={
                "question": "Who may approve it?",
                "user": {"id": "ST-003", "role": "claims_executive"},
                "conversation_id": "conv-1",
            },
        ).json()
        self.assertEqual(approver["value"], "claims_executive")

        # Cross-user isolation on conversation_id
        other_user = self.client.post(
            "/ask",
            json={
                "question": "What is its status?",
                "user": {"id": "CU-10011", "role": "customer"},
                "conversation_id": "conv-1",
            },
        ).json()
        self.assertNotEqual(other_user["mode"], "database")

    def test_chat_attachment_document_ids_scoping(self):
        doc = self.upload(
            "estimate.txt",
            b"Garage estimate total is twelve thousand rupees for front fender.",
        ).json()
        reply = self.client.post(
            "/ask",
            json={
                "question": "Summarize this attachment",
                "user": {"id": "CU-11738", "role": "customer"},
                "document_ids": [doc["id"]],
            },
        ).json()
        self.assertEqual(reply["mode"], "excerpts")
        self.assertTrue(any(e["document_id"] == doc["id"] for e in reply["evidence"]))

        # Another customer passing the same document_id cannot read it
        other = self.client.post(
            "/ask",
            json={
                "question": "Summarize this attachment",
                "user": {"id": "CU-10011", "role": "customer"},
                "document_ids": [doc["id"]],
            },
        ).json()
        self.assertFalse(any(e["document_id"] == doc["id"] for e in other["evidence"]))

    def test_dual_mode_online_offline_selection(self):
        from backend import blob_store, config, db

        offline_health = self.client.get("/health").json()
        self.assertEqual(offline_health["storage"], "local volume")
        self.assertEqual(offline_health["database"], "sqlite")
        self.assertFalse(blob_store.is_online())
        self.assertFalse(db.is_postgres())

        offline_tables = self.client.get(
            "/api/data/tables", headers={"X-User-ID": "ST-003"}
        ).json()
        self.assertEqual(offline_tables["source"], "sqlite")

        mock_blob = unittest.mock.MagicMock()
        mock_client = unittest.mock.MagicMock()
        mock_client.bucket.return_value.blob.return_value = mock_blob

        with (
            patch.object(config, "GCS_BUCKET", "lanesure-test-bucket"),
            patch.object(
                config, "DATABASE_URL", "postgresql://user:pass@127.0.0.1:1/db"
            ),
            patch("google.cloud.storage.Client", return_value=mock_client),
        ):
            online_health = self.client.get("/health").json()
            self.assertEqual(online_health["storage"], "gcs")
            self.assertEqual(online_health["database"], "neon")

            staged = blob_store.stage_for_extraction("abc.txt", b"hello gcs")
            mock_blob.upload_from_string.assert_called_once_with(b"hello gcs")
            self.assertTrue(staged.exists())
            blob_store.finish_staging("abc.txt")
            self.assertFalse(staged.exists())
            blob_store.delete_blob("abc.txt")
            mock_blob.delete.assert_called_once()

            # Unreachable Neon falls back seamlessly to local SQLite
            fallback_res = self.client.get(
                "/api/data/tables", headers={"X-User-ID": "ST-003"}
            )
            self.assertEqual(fallback_res.status_code, 200)
            self.assertEqual(fallback_res.json()["source"], "sqlite")

    def test_manager_dashboard_rbac_and_economics(self):
        self.assertIn('data-page="dashboard"', self.client.get("/dashboard").text)
        self.assertEqual(
            self.client.get("/api/dashboard", headers={"X-User-ID": "CU-11738"}).status_code,
            403,
        )
        self.assertEqual(
            self.client.get("/api/dashboard", headers={"X-User-ID": "ST-003"}).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                "/api/dashboard/mode",
                headers={"X-User-ID": "ST-003"},
                json={"mode": "vectorless_ml"},
            ).status_code,
            403,
        )

        res = self.client.get(
            "/api/dashboard",
            headers={"X-User-ID": "ST-031", "X-User-Role": "claims_manager"},
        )
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["portfolio"]["policies_count"], 3000)
        self.assertEqual(body["claims"]["total"], 1150)
        self.assertEqual(body["claims"]["referred_count"], 70)
        self.assertEqual(body["claims"]["fraud_count"], 41)
        self.assertEqual(
            [a["id"] for a in body["architectures"]],
            ["hybrid_graph", "vectorless_ml", "vectorless_llm"],
        )

        switched = self.client.post(
            "/api/dashboard/mode",
            headers={"X-User-ID": "ST-031"},
            json={"mode": "vectorless_ml"},
        )
        self.assertEqual(switched.status_code, 200)
        self.assertEqual(switched.json()["mode"], "vectorless_ml")
        self.assertEqual(
            self.client.get("/api/dashboard", headers={"X-User-ID": "ST-031"}).json()[
                "active_retrieval_mode"
            ],
            "vectorless_ml",
        )
        self.client.post(
            "/api/dashboard/mode",
            headers={"X-User-ID": "ST-031"},
            json={"mode": "hybrid_graph"},
        )


if __name__ == "__main__":
    try:
        unittest.main()
    finally:
        temporary.cleanup()
