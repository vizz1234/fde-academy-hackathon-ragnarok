"""Transcript clean-up: lossless ID normalising (EC-12, EC-15, EC-17), domain aliases, and 'is there any speech'."""
import pytest

from voice_ai.transcript import has_speech, is_hallucination, normalise_transcript


@pytest.mark.parametrize("heard,expected", [
    ("CL260001184", "CL-26-0001184"),                       # Sarvam keeps the digits and drops the hyphens
    ("cl 26 0001231", "CL-26-0001231"),
    ("CL-26-0001231", "CL-26-0001231"),
    ("CL26-0001231", "CL-26-0001231"),
    ("C L 26 0001231", "CL-26-0001231"),
    ("What is the status of my claim CL260001184?", "What is the status of my claim CL-26-0001184?"),
])
def test_claim_id_normalised(heard, expected):
    assert normalise_transcript(heard) == expected


@pytest.mark.parametrize("heard", [
    "CL-26-1231",           # 4 digits: never pad, leave it for /ask to question
    "CL 26 00012312",       # 8 digits: ambiguous
    "CL2600011",            # too short
    "claim 260001184",      # no CL prefix: not an ID
])
def test_claim_id_never_padded_or_invented(heard):
    assert normalise_transcript(heard) == heard


@pytest.mark.parametrize("heard,expected", [
    ("LSPC 26 015836", "LS-PC-26-015836"),
    ("LS-PC-26-015836", "LS-PC-26-015836"),
    ("ls pc 26015836", "LS-PC-26-015836"),
    ("I am the policyholder on LSPC26015836.", "I am the policyholder on LS-PC-26-015836."),
])
def test_policy_number_normalised(heard, expected):
    assert normalise_transcript(heard) == expected


@pytest.mark.parametrize("heard", ["LS-PC-26-01583", "LS-PC-26-0158366"])
def test_policy_number_wrong_length_left_raw(heard):
    assert normalise_transcript(heard) == heard


@pytest.mark.parametrize("heard,expected", [
    ("Can a customer get cashless repair at garage G 114 today?", "Can a customer get cashless repair at garage G-114 today?"),
    ("g131", "G-131"),
    ("G-185", "G-185"),
])
def test_garage_id_normalised(heard, expected):
    assert normalise_transcript(heard) == expected


@pytest.mark.parametrize("heard", [
    "Is garage G 11 cashless?",       # 2 digits
    "The cashless limit is 1 g 5000",  # not a garage id (4 digits)
    "e.g. 100 claims",
    "gig 114",                        # letter before the g
])
def test_garage_id_false_positives_untouched(heard):
    assert normalise_transcript(heard) == heard


def test_nil_dep_heard_as_depth():
    assert normalise_transcript("tyre pe depreciation kitna katega agar nil depth hai") == \
        "tyre pe depreciation kitna katega agar Nil Dep hai"
    assert normalise_transcript("Nil dip hai?") == "Nil Dep hai?"


def test_nil_dep_correct_text_unchanged():
    assert normalise_transcript("agar Nil Dep hai?") == "agar Nil Dep hai?"
    assert normalise_transcript("Nil Depreciation add-on") == "Nil Depreciation add-on"


def test_tire_spelling_for_indian_usage():
    assert normalise_transcript("tire pe depreciation") == "tyre pe depreciation"
    assert normalise_transcript("the tires wear") == "the tyres wear"


def test_plain_text_and_devanagari_unchanged():
    for t in ["Under the current wording, how soon must a claim be intimated?", "मेरे claim में tyre पे depreciation कितना कटेगा?", ""]:
        assert normalise_transcript(t) == t


def test_do_you_cover_unchanged():
    assert normalise_transcript("do you cover tyres") == "do you cover tyres"


def test_non_string_is_safe():
    assert normalise_transcript(None) == ""


@pytest.mark.parametrize("text,expected", [
    (".", False), ("  .  ", False), ("...", False), ("-", False), ("", False), (None, False), ("?!", False),
    ("a", True), ("5", True), ("हाँ", True), ("Nil Dep", True), ("CL-26-0001184", True),
])
def test_has_speech(text, expected):
    assert has_speech(text) is expected


# ---- hallucinated transcripts: what speech-to-text invents from silence, noise or the assistant's own echo
from voice_ai.transcript import is_hallucination, is_echo_of  # noqa: E402


@pytest.mark.parametrize("text", [
    "Thank you.", "Thanks for watching!", "thank you for watching", "Thanks for watching, see you next time.",
    "you", "You.", "Bye.", "Bye bye.", "Subtitles by the Amara.org community", "Please subscribe to my channel",
    "धन्यवाद।", "...", "Mm.", "Hmm", "Uh", "Okay.", "[Music]", "(silence)", "♪", "Thank you very much.",
])
def test_known_hallucinations_are_dropped(text):
    assert is_hallucination(text) is True


@pytest.mark.parametrize("text", [
    "What is the status of my claim CL-26-0001184?",
    "Thank you, and what is the deductible?",           # real speech that merely starts politely
    "How soon must a claim be intimated?",
    "Mere claim mein tyre pe depreciation kitna katega?",
    "Yes", "No", "Stop", "Which claim",                  # short but meaningful
])
def test_real_questions_are_kept(text):
    assert is_hallucination(text) is False


def test_echo_of_the_assistants_own_voice_is_detected():
    spoken = "Under the current wording you must report an own damage claim within forty eight hours of the loss."
    assert is_echo_of("report an own damage claim within forty eight hours", spoken) is True
    assert is_echo_of("Under the current wording you must report", spoken) is True


def test_a_real_interruption_is_not_echo():
    spoken = "Under the current wording you must report an own damage claim within forty eight hours of the loss."
    assert is_echo_of("What about tyres?", spoken) is False
    assert is_echo_of("Wait, which wording version is that?", spoken) is False


def test_echo_needs_something_spoken():
    assert is_echo_of("hello there", "") is False
    assert is_echo_of("", "some answer") is False


@pytest.mark.parametrize("junk", ["and the", "And the.", "the", "of the", "and", "to the", "और", "और का", "तो और"])
def test_stray_function_words_are_noise_not_a_question(junk):
    assert is_hallucination(junk) is True


@pytest.mark.parametrize("real", ["and the deductible", "the claim", "what about the policy", "और डिडक्टिबल"])
def test_function_words_with_content_are_kept(real):
    assert is_hallucination(real) is False
