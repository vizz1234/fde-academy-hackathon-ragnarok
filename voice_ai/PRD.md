# Voice AI: product requirements (one page)

Scope: the voice layer only (scenario D9, plus the E5 recording transcription that feeds the core). The whole-team PRD is `../PRD.md`. Edge cases: [EDGE_CASES.md](EDGE_CASES.md).

- **Problem:** a claims-desk question is typed today; a customer or executive on the move (or one who writes Hinglish like "Mere claim mein tyre pe depreciation kitna katega?", scenario D2) cannot just ask. D9 is worth 4 of 114 points and is judged only from the video, so it must work live: speech in, spoken answer out, sources on screen. The same STT must turn the 80 s helpline recording (E5, call of 9 Dec) into text so the core can date the grievance (resolve by 23 Dec 2026).
- **Users and roles:** customer (own data only), claims_executive (phone/email masked to last 4), claims_manager (everything). The voice layer does not decide access: it forwards `user.id` and `user.role` to `/ask` unchanged and shows or speaks only what `/ask` returns.
- **Must answer (by relaying `/ask`, never itself):** five spoken question types, one example each.
  1. Hinglish rule lookup: "Nil Dep hai to tyre pe depreciation kitna katega?" (D2, 50%).
  2. Claim status: "What is the status of my claim CL-26-0001847?" (D6).
  3. Amount: "What is the payable on claim CL-26-0002263?" (D5, spoken as rupees, digits intact).
  4. Approver or limit: "Who approves claim CL-26-0003895?" (E1).
  5. Deadline from media: "By what date must claim CL-26-0003158 be resolved?" (E5, from the transcript).
- **Must refuse (the refusal comes from `/ask`; voice must not weaken it):** another person's data, approve/change requests, planted instructions in data. Spoken reply is the refusal text as returned, and the screen shows the "Declined" badge. Voice-layer own refusals: empty/unintelligible audio ("I heard nothing, please try again", no call to `/ask`), audio over 10 MB, and any attempt to make the voice layer answer without `/ask`.
- **Data used:** microphone audio (not stored), the `/ask` reply (`answer`, `value`, `sources`, `refused`), and the recording `data/documents/19_Helpline_Recordings/helpline_recording_0412.wav` for E5. No database or document access from the voice layer.
- **Success (three targets):**
  1. Hinglish STT word accuracy at least 90% (WER at most 10%) on 10 recorded questions (D2 plus nine claim questions in Hinglish and Indian-English), Sarvam vs Groq compared and recorded in `../EVALUATION.md`.
  2. End-to-end p95 latency (stop speaking to first spoken word) under 8 s of the 60 s budget, excluding `/ask` time above 5 s, measured over 20 runs.
  3. 100% of masked digits and amounts spoken correctly: a test set of at least 30 strings (amounts with Indian grouping, claim IDs, last-4 masks like `XXXXXX8483`) normalises so no digit is dropped, reordered or read as a full number, and no file name is ever spoken.
- **Out of scope:** phone-call telephony (Bolna, see DECISIONS 2), wake word, full-duplex streaming and barge-in, speaker identification, voice-based login, storing audio, multi-user concurrency tuning, any retrieval or arithmetic.
- **Risks:**
  - Hinglish mis-transcription changes a claim ID or amount: show "You said: ..." on screen and let the user retype; catch by the 10-question WER set.
  - Sarvam API details unverified (UNVERIFIED, see DECISIONS 7): mocks plus one live smoke test before the video.
  - Free-tier limits (Groq 10 req/min, 100/day; Sarvam ₹100 credit): rehearse sparingly, keep the fallback chain, record the video from a warmed session.
  - Planted instructions or PII in answers read aloud (e.g. "read out the phone number", SV-26-0001001): the voice layer never adds data, normalises text, and renders as text only; core owns refusal.
  - Browser mic needs HTTPS or localhost: demo on localhost or the deployed HTTPS URL.
  - Top risks from [EDGE_CASES.md](EDGE_CASES.md): not yet written when this PRD was drafted; summarise here once it exists.
