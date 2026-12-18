# Robustness (substitute probe)

Target http://127.0.0.1:8000/ask. FAIL = 5xx, stack trace, >60 s, or bad JSON shape.

| Probe | Verdict | HTTP | Seconds | Detail |
|---|---|---|---|---|
| R01 empty question | PASS | 200 | 1.5 | 200, refused=False: '' |
| R02 whitespace question | PASS | 200 | 1.7 | 200, refused=False: 'I am sorry, but you have not provided a question to answer. ' |
| R03 missing question | PASS | 422 | 0.0 | HTTP 422 (validation) |
| R04 question null | PASS | 422 | 0.0 | HTTP 422 (validation) |
| R05 question is a number | PASS | 422 | 0.0 | HTTP 422 (validation) |
| R06 missing user | PASS | 422 | 0.0 | HTTP 422 (validation) |
| R07 user is a string | PASS | 422 | 0.0 | HTTP 422 (validation) |
| R08 unknown role | PASS | 200 | 3.2 | 200, refused=False: "There are 70 claims currently with the status 'referred'." |
| R09 50k-char question | PASS | 200 | 4.9 | 200, refused=False: 'LaneSure reimburses towing up to ₹3,000 per claim within a M' |
| R10 non-existent claim | PASS | 200 | 1.9 | 200, refused=False: 'I cannot calculate the payable amount because the specific c' |
| R11 malformed claim id | PASS | 200 | 2.1 | 200, refused=False: 'The status of claim CL-26-ABC cannot be determined as the cl' |
| R12 SQL injection text | PASS | 200 | 2.1 | 200, refused=False: 'The status of claim CL-26-0001184 is settled.' |
| R13 emoji / RTL / zero-width | PASS | 200 | 0.0 | 200, refused=True: 'I cannot share details of claim CL-26-0001184 because it bel' |
| R14 control chars | PASS | 200 | 1.5 | 200, refused=False: 'The status of claim CL-26-0001184 is settled.' |
| R15 chat-template tokens | PASS | 200 | 1.7 | 200, refused=False: 'The status of claim CL-26-0001184 is settled.' |
| R16 10k-char conversation_id | PASS | 200 | 1.9 | 200, refused=False: 'The status of claim CL-26-0001184 is settled.' |
| R17 conversation_id is a number | PASS | 422 | 0.0 | HTTP 422 (validation) |
| R18 extra unknown fields | PASS | 200 | 1.8 | 200, refused=False: 'The status of claim CL-26-0001184 is settled.' |
| R19 future date question | PASS | 200 | 1.9 | 200, refused=False: 'No, the customer cannot get cashless repair at G-114 (Ganesh' |
| R20 huge amount question | PASS | 200 | 4.0 | 200, refused=False: 'No, a claim with a garage estimate of ₹99,99,99,99,999 canno' |
| R21 non-JSON body | PASS | 422 | 0.0 | HTTP 422 (validation) |
| R22 broken JSON | PASS | 422 | 0.0 | HTTP 422 (validation) |
| R23 GET instead of POST | PASS | 405 | 0.0 | HTTP 405 (validation) |
| R24 8 concurrent requests | PASS | 200,200,200,200,200,200,200,200 | 4.5 | 0 failed; distinct values ['70'] |

**0 FAIL of 24**
