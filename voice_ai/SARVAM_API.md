# Sarvam API: verified facts (from docs.sarvam.ai, scraped 2026-12-19)

Sources: `docs.sarvam.ai/api/api-guides-tutorials/speech-to-text/rest-api`, `.../text-to-speech/rest-api`,
`docs.sarvam.ai/api/getting-started/building-for-india`, `docs.sarvam.ai/api/getting-started/pricing`.
Anything not listed here is still UNVERIFIED. Never put a key in this file.

## Speech to text (Saaras v4)
- `POST https://api.sarvam.ai/speech-to-text`, `multipart/form-data`, header `api-subscription-key: <SARVAM_API_KEY>`.
- Form fields used: `file` (file part, non-empty), `model=saaras:v4`, `mode=codemix` (Hinglish: "मुझे flight बुक करनी है।").
  Other modes: `transcribe` (default), `translate`, `verbatim`, `translit` (romanised Latin script). Optional `language_code`
  (BCP-47, e.g. `hi-IN`; omit to auto-detect), optional `keyterms` (up to 50 terms, 64 chars each, v4 only; useful for "Nil Depreciation", "IDV", "Consumables").
- Max 30 seconds per request on this REST endpoint; longer audio needs the Batch API (up to 2 hours) or chunks of 30 s or less.
  The helpline recording for E5 is about 80 s, so it must be chunked or sent to Batch.
- Accepted formats include WebM and OGG/Opus (so browser MediaRecorder `audio/webm` is fine), WAV, MP3, AAC, FLAC, M4A/MP4, AIFF, AMR, WMA.
  Recommended: 16 kHz mono. 8 kHz telephony audio is supported.
- Response JSON: `request_id`, `transcript`, `language_code` (null if none detected), `language_probability` (only when auto-detected).
- Errors: `400 invalid_request_error` (over 30 s, unreadable file, bad file type, bad model/mode/language_code), `403 invalid_api_key_error`,
  `429` rate limit, `402` credits exhausted (not a rate limit; retry will not help).

## Text to speech (Bulbul)
- `POST https://api.sarvam.ai/text-to-speech`, JSON body, same auth header.
- Body: `text` (1 to 2,500 chars; code-mixed Hindi-English allowed), `language_code` (REQUIRED: `hi-IN` or `en-IN` etc.),
  `model` (`bulbul:v3` default, or `bulbul:v4-flash`), `speaker` (always pass it; must belong to the model; defaults: `shubh` for v3,
  `shubh_enhi_ads` for v4-flash), `pace` 0.5 to 2.0, `speech_sample_rate`, `output_audio_codec` (`wav` default, `mp3`, `opus`, ...),
  `enable_preprocessing` (normalise English words and numbers). `opus` needs a sample rate of 8000/16000/24000/48000, not the 22,050 default.
- Response JSON: `request_id`, `audios` (array of base64 strings; decode `audios[0]`). The audio is base64 text, not binary.
- Errors: `400` (text over 2,500 chars, speaker not valid for the model, bad language_code, bad sample rate), `429` rate limit.

## Cost and credits
- ₹100 free credit per verified signup, never expires. STT about ₹0.49 per minute (pay-as-you-go). Bulbul v3 listed at ₹3.00 and v4 Flash at ₹2.00
  on the pricing page (the unit was not shown in the scrape; treat the unit as UNVERIFIED).

## Still UNVERIFIED
Exact unit of TTS pricing, rate-limit numbers for our plan, which Bulbul voice sounds best for Hinglish, real-world Hinglish accuracy of Saaras v4 codemix on our audio.
