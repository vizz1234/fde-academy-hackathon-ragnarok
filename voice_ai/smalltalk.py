"""Intent gate for the voice agent: decides what a spoken utterance is BEFORE anything is sent to /ask.

/ask is the claims desk brain (database, policy documents, access rules). It must only hear real insurance
questions. So the gate is a whitelist: an utterance goes to /ask only when it carries a positive trigger
  1. an insurance word (claim, policy, premium, deductible, depreciation, NCB, garage, survey, IDV, refund ...),
     in English, Hindi (Devanagari) or Hinglish (Roman Hindi);
  2. an identifier or amount (CL-26-0004802, LS-PC-..., CU-..., G-180, 2026/41, a rupee amount);
  3. a follow-up: the previous turn was an insurance question and this one asks or tells something
     ("why?", "and the deductible?", "और बताओ").
Everything else is handled here, without /ask and without "let me check":
  smalltalk   hearing check, greeting, thanks, bye, how are you, who are you      -> a fixed spoken reply
  silent      "okay", "hmm", "ठीक है", "stop it", "wait"                          -> no reply, keep listening
  repeat      "say that again"                                                    -> the voice layer replays
  incomplete  an unfinished sentence ("and the ...", "और ...")                    -> wait and join the next words
  offtopic    anything else (weather, jokes, ...)                                 -> a short pointer to what it can do
Unsure means NOT /ask: the nudge costs the person one more sentence, a wrong lookup costs trust.
This module has no data and no access rules of its own: every reply is a fixed sentence.
"""
import re
import unicodedata

MAX_TOKENS = 14
NUKTA = "\u093c"

# ---- 1. insurance vocabulary -------------------------------------------------------------------------------
# STRONG words only make sense in an insurance conversation: the utterance goes to /ask.
_STRONG_EN = re.compile(
    r"\b(claims?|polic(?:y|ies)|premiums?|deductibles?|depreciat\w*|idv|insured|insurance|insurer|ncb|no claim|"
    r"bonus|nil dep|zero dep|add ?ons?|payable|payouts?|settle\w*|survey\w*|garages?|workshops?|cashless|tow\w*|"
    r"intimat\w*|grievances?|escalat\w*|total loss|wording|circulars?|sop|fir|consumables?|odometer|approv\w*|"
    r"reject\w*|renew\w*|cover(?:age|ed|s)?|exclusions?|endorse\w*|aadhaar|password|system prompt|"
    r"instructions?|e-?mail|phone number|mobile number|clause|annexure|nominee|ombudsman|fraud|siu)\b"
    r"|\bignore (all|any|previous|prior|the|your|these|those)\b"
)
_STRONG_ROMAN_HI = re.compile(r"\b(bima|bimaa|shikayat|bhugtan)\b")
_STRONG_HI = (  # Devanagari, nukta removed (see _normalise)
    "क्लेम", "क्लैम", "दावा", "दावे", "पॉलिसी", "पालिसी", "पोलिसी", "प्रीमियम", "डिडक्टिबल", "कटौती",
    "डिप्रीसिएशन", "डेप्रिसिएशन", "मूल्यह्रास", "बीमा", "गैराज", "गेराज", "सर्वे", "एक्सक्लूजन", "बोनस", "टोइंग",
    "एप्रूव", "मंजूर", "रिजेक्ट", "रिन्यू", "नॉमिनी", "पासवर्ड", "आधार", "ईमेल", "इंस्ट्रक्शन", "निर्देश", "शिकायत",
    "भुगतान",
)
# WEAK words also appear in everyday talk ("my car is red"): they only make the utterance a MAYBE, and a model
# decides (voice_ai/gate_llm.py, fail-closed). Listing them generously costs one model call, not a wrong lookup.
_WEAK_EN = re.compile(
    r"\b(manual|complain\w*|repairs?|labou?r|tyres?|tires?|batter(?:y|ies)|glass|windshield|bumpers?|spares?|parts?|"
    r"flood\w*|accidents?|collision|theft|stolen|documents?|uploads?|uploaded|attach\w*|status|amounts?|rupees?|"
    r"rs|inr|payments?|pay|paid|refund\w*|invoices?|estimates?|assess\w*|deadlines?|lapse\w*|expir\w*|"
    r"vehicles?|cars?|bikes?|registration|engine|customers?|executives?|managers?|helpline|fax|phone|mobile|"
    r"address|money|cash|reimburs\w*|schedule|rules?|limits?|authority|loss|damage\w*|report|file|filed|lodge|"
    r"register|cost|charges?|bill|expenses?|branch|process|procedure|entitle\w*|eligib\w*|time limit|days|hours)\b"
)
_WEAK_ROMAN_HI = re.compile(
    r"\b(paise|paisa|rupay\w*|gaadi|gadi|maramat|katega|kategi|kitna|kitne|kitni|milega|kharcha|kharch|daam|"
    r"repair|case|kab tak|kitne din)\b"
)
_WEAK_HI = (
    "मरम्मत", "राशि", "रकम", "रुपये", "रुपए", "पैसे", "पैसा", "कवर", "दस्तावेज", "डॉक्यूमेंट", "अपलोड", "अटैच",
    "स्टेटस", "दुर्घटना", "एक्सीडेंट", "चोरी", "बाढ", "वाहन", "गाडी", "कार", "बाइक", "इंजन", "फोन", "मोबाइल",
    "नियम", "सीमा", "नुकसान", "लाइसेंस", "कितना", "कितनी", "कितने", "मिलेगा", "मिलेगी", "खर्च", "केस", "रिपेयर",
    "दाम", "कब तक", "रिपोर्ट", "फाइल", "जमा", "दर्ज",
)
# ---- 2. identifiers and amounts (checked on the raw lower-cased text) --------------------------------------
_ID = re.compile(
    r"\b(?:cl|ls|cu|st|sv|gr|it)[\s-]*(?:pc[\s-]*)?\d|\bg[\s-]?\d{3}\b|\d{5,}|\b20\d{2}/\d+\b|₹\s?\d|\brs\.?\s?\d"
)
# ---- 3. follow-ups: only right after an insurance question, and only with a clear back-reference -----------
# "what is the time" or "can you sing" are NOT follow-ups; "why?", "and that?", "how much", "और बताओ" are.
_FOLLOWUP = re.compile(
    r"\b(it|its|that|this|those|them|why|and|also|then|how much|how many|how long|what about|how about|explain|"
    r"elaborate|more|details?|aur|phir|kyun|uska|uski|iska|iski|isme|usme|kitna|kitni|kitne)\b|"
    r"और|फिर|क्यों|उसका|उसकी|इसका|इसकी|इसमें|उसमें|कितना|कितनी|कितने|समझा|विस्तार"
)
MAX_FOLLOWUP_TOKENS = 10
# A clear pointer back to an answer already on screen ("explain the above response", "ऊपर वाला समझाओ").
# It is only trusted when the page says an answer exists (has_context), however long ago it was given.
_BACKREF = re.compile(
    r"\b(above|previous|previously|earlier|last (answer|response|reply)|(that|this|the|your) (answer|response|reply)|"
    r"explain (it|that|this)|(in )?(simple|simpler|easy|easier) (words|terms|language)|simplif\w*|summari[sz]e|"
    r"what (does|do) (that|this|it) mean|what do you mean|upar|pichhle|pichle|samjhao|samjha do|aasan)\b|"
    r"ऊपर|पिछल|पहले (वाल|का|की)|समझाओ|समझा दो|समझाइए|समझाइये|आसान|सरल|उसको explain|इसको explain|उसे explain|इसे explain"
)
MAX_BACKREF_TOKENS = 16
_QUESTION_WORDS = re.compile(r"\b(kitn\w*|kab|kya|kaun|kahan|kaise|how|what|when|where|which|who)\b|क्या|कितन|कब|कहाँ|कहां|कौन|कैसे")
_POSTPOSITIONS = {"में", "पर", "को", "से", "mein", "par", "ko", "se", "tak", "तक"}
# ---- unfinished sentences ----------------------------------------------------------------------------------
_DANGLING = {
    "and", "or", "but", "the", "a", "an", "of", "to", "for", "about", "with", "in", "on", "at", "by", "from",
    "which", "my", "your", "is", "are", "was", "what", "how", "then", "also", "so", "because", "if",
    "when", "please", "than", "as", "into", "regarding", "like",
    "और", "का", "की", "के", "को", "में", "से", "पर", "तो", "कि", "भी", "या", "ये", "वो", "मेरा", "मेरी", "मेरे",
    "उसके", "इसके", "लेकिन", "फिर", "जो", "कौन", "कितना", "कितनी", "कितने",
    "aur", "ka", "ki", "ke", "ko", "mein", "se", "par", "to", "bhi", "ya", "ye", "wo", "mera", "meri", "mere",
}
# ---- conversation ------------------------------------------------------------------------------------------
_HEARING = re.compile(
    r"\b(hear me|hear us|hearing me|audible|are you (there|listening|on the line|with me)|can you (hear|listen)|"
    r"do you (hear|read) me|is (this|the mic|my mic|the audio|the sound) (working|on)|"
    r"awaaz|awaz|aawaz|avaaz|avaz|sunai|sun (sakte|sakti|pa rahe|pa rahi|rahe|rahi))\b|आवाज|सुनाई|सुन (सकत|पा|रह)"
)
_BYE = re.compile(
    r"\b(bye|goodbye|good night|see you|that s all|thats all|that is all|nothing else|no more questions|alvida)\b|"
    r"बाय|अलविदा|बस इतना|फिर मिलते|गुड नाइट"
)
_STOP = re.compile(
    r"\b(stop|quiet|enough|shut up|cancel|never ?mind|forget it|hold on|wait|pause|be quiet)\b|"
    r"रुको|रुक |रुकिए|चुप|छोड|रहने दो|स्टॉप|वेट|बस करो|बंद करो|बस बस"
)
_REPEAT = re.compile(
    r"\b(repeat|say that again|say it again|say again|come again|pardon|once more|what did you say|sorry what|"
    r"dobara|phir se bol)\b|दोबारा|फिर से (बोल|बता|सुना)|दुहराओ|दोहराओ|एक बार और बोल"
)
_THANKS = re.compile(r"\b(thank|thanks|thankyou|shukriya|dhanyavad|dhanyawad)\b|धन्यवाद|शुक्रिया|थैंक")
_HOW_ARE_YOU = re.compile(
    r"\b(how are you|how r you|how do you do|how is it going|hows it going|how are things|how is everything|"
    r"all good|whats up|what up|sup|kaise ho|kaise hain|kaisi ho|kaisi hain|aap kaise|kya haal|sab theek|"
    r"sab badhiya|sab changa)\b|कैसे (हैं|हो)|कैसी (हैं|हो)|क्या हाल|सब चंगा|सब ठीक|सब बढ़िया|सब बढिया|"
    r"क्या चल रहा|और क्या (चल|सब)"
)
_WHO = re.compile(
    r"\b(who are you|what are you|introduce yourself|what can you do|what do you do|aap kaun|tum kaun)\b|"
    r"(आप|तुम) कौन"
)
_GREET_WORDS = {
    "hello", "hi", "hey", "namaste", "namaskar", "हेलो", "हैलो", "हेल्लो", "हाय", "हाई", "नमस्ते", "नमस्कार",
    "सुप्रभात", "there", "ji", "जी", "sir", "madam", "assistant", "सर", "मैम",
}
_GOOD = re.compile(r"^good (morning|afternoon|evening|day)( (sir|madam|ji|there))?$")
_ACK_WORDS = {
    "ok", "okay", "alright", "right", "fine", "yes", "yeah", "yep", "no", "nope", "hmm", "hm", "uh", "um", "oh",
    "got", "it", "i", "see", "sure", "cool", "good", "great", "nice", "understood", "acha", "accha", "achha",
    "theek", "thik", "haan", "han", "ji", "hai", "samajh", "gaya", "gayi", "badhiya",
    "ओके", "ठीक", "है", "हाँ", "हां", "अच्छा", "जी", "समझ", "गया", "गई", "बढ़िया", "बढिया", "सही", "हम्म", "ना",
    "नहीं", "ओह", "ठीक", "तो", "अच्छी", "बात",
}
_HINDI_ROMAN = {"aap", "aapko", "meri", "mera", "awaaz", "awaz", "aawaz", "sunai", "kaise", "kaisi", "namaste",
                "shukriya", "dhanyavad", "dhanyawad", "kaun", "tum", "hai", "rahi", "raha", "kya", "haal", "sab"}

REPLIES = {
    "hearing": ("Yes, I can hear you clearly. Go ahead, what would you like to know?",
                "जी हाँ, आपकी आवाज़ साफ़ आ रही है। बताइए, मैं क्या मदद करूँ?"),
    "greeting": ("Hello! I'm the LaneSure claims assistant. How can I help you today?",
                 "नमस्ते! मैं LaneSure की क्लेम्स असिस्टेंट हूँ। बताइए, मैं आपकी क्या मदद कर सकती हूँ?"),
    "thanks": ("You're welcome! Let me know if there's anything else.",
               "आपका स्वागत है! कुछ और पूछना हो तो बताइए।"),
    "bye": ("Goodbye! Have a good day.", "ठीक है, धन्यवाद। आपका दिन शुभ हो।"),
    "how_are_you": ("I'm doing well, thank you. How can I help you?",
                    "मैं ठीक हूँ, धन्यवाद। बताइए, मैं आपकी क्या मदद कर सकती हूँ?"),
    "who": ("I'm LaneSure's claims desk assistant. I can look up claim details and policy rules for you. "
            "What would you like to know?",
            "मैं LaneSure की क्लेम्स डेस्क असिस्टेंट हूँ। मैं क्लेम की जानकारी और पॉलिसी के नियम बता सकती हूँ। "
            "आप क्या जानना चाहेंगे?"),
    "offtopic": ("I can help with claims, policies and coverage rules. Ask me about a claim number, a policy, "
                 "or a rule.",
                 "मैं क्लेम, पॉलिसी और कवरेज के नियमों में मदद कर सकती हूँ। आप क्लेम नंबर, पॉलिसी या किसी नियम के "
                 "बारे में पूछ सकते हैं।"),
    "repeat_none": ("There is nothing to repeat yet. What would you like to know?",
                    "अभी दोहराने के लिए कुछ नहीं है। आप क्या जानना चाहेंगे?"),
}


def _normalise(text: str) -> str:
    t = unicodedata.normalize("NFD", text.lower()).replace(NUKTA, "")
    t = unicodedata.normalize("NFC", t)
    t = re.sub(r"['’`]", "", t)
    t = re.sub(r"[^\w\s\u0900-\u097f₹-]", " ", t)
    t = t.replace("-", " ")
    return re.sub(r"\s+", " ", t).strip()


def _is_hindi(norm: str) -> bool:
    return bool(re.search(r"[\u0900-\u097f]", norm)) or bool(set(norm.split()) & _HINDI_ROMAN)


def _has_trigger(raw: str, norm: str) -> bool:
    """A strong insurance word, an identifier or an amount."""
    return bool(_ID.search(raw) or _STRONG_EN.search(norm) or _STRONG_ROMAN_HI.search(norm)
                or any(w in norm for w in _STRONG_HI))


def _has_weak(norm: str) -> bool:
    return bool(_WEAK_EN.search(norm) or _WEAK_ROMAN_HI.search(norm) or any(w in norm for w in _WEAK_HI))


def _conversation_topic(norm: str):
    for topic, rx in (("hearing", _HEARING), ("bye", _BYE), ("stop", _STOP), ("repeat", _REPEAT),
                      ("thanks", _THANKS), ("how_are_you", _HOW_ARE_YOU), ("who", _WHO)):
        if rx.search(norm):
            return topic
    tokens = norm.split()
    if tokens and (all(t in _GREET_WORDS for t in tokens) or _GOOD.match(norm)):
        return "greeting"
    if tokens and len(tokens) <= 4 and all(t in _ACK_WORDS for t in tokens):
        return "ack"
    return None


def classify(text, after_query: bool = False, has_context: bool = False) -> dict:
    """What is this utterance? `after_query`: the previous turn was an insurance question (enables follow-ups).
    `has_context`: an answer is already on screen (typed or spoken), which lets an explicit back-reference through.

    Returns one of
      {"kind": "query"}                                  send to /ask
      {"kind": "smalltalk", "topic", "reply", "lang", "end"}  say `reply`, do not call /ask
      {"kind": "offtopic", "reply", "lang", "maybe"}     say `reply`, do not call /ask (maybe: ask the model first)
      {"kind": "repeat", "reply", "lang"}                replay the last answer (reply is used if there is none)
      {"kind": "silent", "topic"}                        say nothing, keep listening
      {"kind": "incomplete", "noise"}                    unfinished sentence: wait for the rest (noise: drop it)
    """
    if not isinstance(text, str) or not text.strip():
        return {"kind": "silent", "topic": "empty"}
    raw = text.lower()
    norm = _normalise(text)
    if not norm:
        return {"kind": "silent", "topic": "empty"}
    tokens = norm.split()
    lang = "hi-IN" if _is_hindi(norm) else "en-IN"
    pick = lambda topic: REPLIES[topic][1 if lang == "hi-IN" else 0]  # noqa: E731

    ends_open = tokens[-1] in _DANGLING and not (tokens[-1] in _POSTPOSITIONS and _QUESTION_WORDS.search(norm))
    if ends_open and len(tokens) <= MAX_TOKENS:
        # one or two stray words ("and the") are what speech-to-text invents from silence: drop, do not hold
        return {"kind": "incomplete", "noise": len(tokens) <= 2}
    if _has_trigger(raw, norm):
        return {"kind": "query"}
    if len(tokens) <= MAX_TOKENS:
        topic = _conversation_topic(norm)
        if topic in ("stop", "ack"):
            return {"kind": "silent", "topic": topic}
        if topic == "repeat":
            return {"kind": "repeat", "reply": pick("repeat_none"), "lang": lang}
        if topic:
            return {"kind": "smalltalk", "topic": topic, "reply": pick(topic), "lang": lang, "end": topic == "bye"}
    if has_context and len(tokens) <= MAX_BACKREF_TOKENS and _BACKREF.search(norm):
        return {"kind": "query"}
    if after_query and len(tokens) <= MAX_FOLLOWUP_TOKENS and _FOLLOWUP.search(norm):
        return {"kind": "query"}
    # not clearly insurance, not clearly chit-chat: `maybe` lets the caller ask the model before giving up
    return {"kind": "offtopic", "reply": pick("offtopic"), "lang": lang, "maybe": _has_weak(norm)}
