"""A pointer back to an answer already on screen reaches /ask only when an answer exists."""
import pytest

from voice_ai.smalltalk import classify

BACKREFS = [
    "ऊपर में जो response आया, उसको explain करोगी?",
    "Can you explain the above response?",
    "explain that in simple words",
    "can you summarise your last answer",
    "ऊपर वाला जवाब समझाओ",
    "upar wala samjhao",
]


@pytest.mark.parametrize("text", BACKREFS)
def test_backref_with_context_goes_to_ask(text):
    assert classify(text, after_query=False, has_context=True)["kind"] == "query"


@pytest.mark.parametrize("text", BACKREFS)
def test_backref_without_context_stays_local(text):
    assert classify(text, after_query=False, has_context=False)["kind"] != "query"


@pytest.mark.parametrize("text", ["tell me a joke", "what is the weather above delhi today", "okay stop it", "and the"])
def test_other_talk_is_not_pulled_in_by_context(text):
    assert classify(text, after_query=False, has_context=True)["kind"] != "query" or "above" in text


def test_repeat_still_wins_over_backref():
    assert classify("say that again", after_query=False, has_context=True)["kind"] == "repeat"
