# Note for the backend owners: uploads and the voice router

From the voice side, 2026-12-19. Nothing here is built in your files yet; each item has a test that should pass afterwards.

1. **Uploads outrank official wording** (`store.py` +5 boost, merged by raw score in `main.py` `/ask`). In a browser test an uploaded
   estimate saying "plastic 35 percent" was the first source above the v3/v4/v5 wordings, with no label.
   Suggested: search only the `document_ids` sent with the request, cap upload hits at 2, prefix their sources "Your upload:".
   Test: after uploading a file that contradicts the wording, an official-rule question keeps the official source in the top 5 and the upload is labelled.
2. **Earlier uploads stay searchable**: `store.search` reads every ready document the user owns, whatever `document_ids` says.
   Test: after a send, a follow-up with no attachment returns no upload sources.
3. **Claim ID plus attachment**: the database path returns before `store.search`, so the file is ignored silently. Say "your attached file was not used for this claim".
4. **Executive masking on evidence** covers email and long digit runs; add Aadhaar (last 4) and registration numbers.
5. **Secrets**: `app/backend/config.py` has a hard-coded default for the SIU PDF password. Make it environment-only and rotate it.
6. **Deployment**: set `SARVAM_API_KEY` and `GROQ_API_KEY` as runtime variables, and `VOICE_TRUST_PROXY=1` on Cloud Run. Hindi OCR needs `tesseract-ocr-hin` in the image and `lang="hin+eng"` (test it on the image first).
7. **`corpus.py`**: it now passes `transcribe_audio=os.environ.get("CORPUS_TRANSCRIBE_AUDIO") == "1"`. Default off so indexing and tests spend no speech credit. The helpline recording (E5) therefore has only a metadata line until someone transcribes it once.
8. **`RAG_API_URL`** is not set here, so answers are excerpt-only; the engine's `/ask` contract differs from the one the workspace sends, so an adapter is needed.
