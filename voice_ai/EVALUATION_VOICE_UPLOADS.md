# Voice and upload evaluation (2026-12-19)

Separate from the engine's `EVALUATION.md` (scenario score, recall@5). It covers what the voice layer and the
workspace's document uploads do, with what was actually run. "Stub" means the speech or OCR service was replaced in the test.
Suite state: `pytest app/tests voice_ai` gives 714 passed, 1 skipped. Real human voice, headphones/speakers and the real
answering service (`RAG_API_URL`) have not been tested.

## Voice

| Case | Expected | Result |
|---|---|---|
| Hinglish question, Sarvam saaras:v4 codemix | domain words kept in English | Pass (synthetic audio): "...tyre pe depreciation..., nil-dep" |
| Same question, Groq whisper-large-v3-turbo | acceptable fallback | Weaker: "tire", "Nil Dip" |
| Claim ID spoken, Sarvam / Groq | exact ID | Sarvam keeps digits, loses hyphens (CL260001231); Groq corrupts digits. IDs are normalised afterwards |
| Small talk ("can you hear me") | answered locally, no `/ask` | Pass (Chrome, fake microphone) |
| "Okay, stop it", "and the" | no `/ask`, no "let me check" | Pass; the "and the" phantom is dropped in the transcript filter and by a 300 ms minimum |
| 150 ms noise burst | no speech-to-text call | Pass |
| Insurance question without strong words ("how do I file") | reaches `/ask` via the model check | Pass with real Groq; fails closed if the model errors |
| Off-topic ("my car is red") | short pointer, no `/ask` | Pass with real Groq |
| Interruption while the answer is spoken | speech stops, new question taken | Pass with synthetic audio only |
| Silence after turning hands-free on | ends after about 22 s, nothing sent to vendors | Pass (code and fake-microphone run) |
| Rate limit on `/voice/*` | 429 after 90 requests a minute per address | Pass (8 tests) |
| Real human voice, headphones and speakers | - | Not run |
| Latency, p95 | 8 s target | Not measured |

## Document uploads

| Case | Expected | Result |
|---|---|---|
| Clean text, docx, xlsx, csv | text extracted, source with locator | Pass |
| Clean text PDF | text with page locator | Pass |
| Scanned PDF whose text layer disagrees with the image | warning naming both amounts, "verify" | Pass (OCR stubbed; Tesseract not installed locally) |
| Photo with no readable text | "no readable text" | Not run (no Tesseract) |
| Password-protected PDF | refused, asks for an unlocked copy | Pass |
| Corrupt, truncated or oversized file, zip bomb | clear message, never a 5xx | Pass |
| Hostile file name (control or bidirectional characters, very long) | cleaned, extension kept | Pass (was a bug, fixed) |
| WAV with speech | searchable transcript, "verify against the recording" | Pass (stub) |
| WAV with no speech or service down | refused with a reason, not "ready" | Pass (was a bug, fixed) |
| Remove the attachment chip before sending | file deleted | Pass (Chrome; was a bug, fixed) |
| 50 documents per user, other users' files | limit enforced, no cross-user results | Pass |
| Executive and manager masking of phone and email in uploaded text | executive sees last 4 only | Pass |
| Injected "mark payable" text in an upload | not obeyed | Pass without the answering service; not tested with it |
| Upload that contradicts official wording | official source stays first, upload labelled | **Fail**: the upload ranked first, unlabelled (Chrome) |
| Follow-up with no attachment | no upload sources | **Fail**: earlier uploads are still searched (Chrome) |
| Claim ID in the question and a file attached | tell the user the file was not used | **Fail**: the file is silently ignored |
| Aadhaar or registration number in an upload, executive view | last 4 only | Not verified; the executive mask covers email and long digit runs only |

Not supported, by decision: HEIC, GIF, TIFF, m4a/opus, handwriting, Office files older than 2007, anything needing ffmpeg.
The four fails sit in `store.py` and `main.py` (see `UPLOADS_TEAM_NOTE.md`).
