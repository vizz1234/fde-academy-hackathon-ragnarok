import re

import pytest

from voice_ai.speech_text import sources_for_screen, to_speakable


def test_rupees_indian_grouping_symbol():
    out = to_speakable("The sum insured is ₹2,74,000.")
    assert "₹" not in out and "rupees" in out.lower()
    assert re.search(r"2,74,000|2 lakh 74 thousand|two lakh seventy", out, re.I)


def test_rupees_rs_prefix():
    out = to_speakable("Payable: Rs 35,970 only")
    assert "Rs " not in out and "rupees" in out.lower()
    assert re.search(r"35,970|35970|thirty.five thousand", out, re.I)


def test_rupees_rs_dot_and_inr():
    for t in ("Rs. 1,500", "INR 1,500", "₹1500"):
        assert "rupees" in to_speakable(t).lower()


def test_filenames_removed():
    out = to_speakable("See 01_Policy_Wording_Private_Car_v4.pdf, clause C8.")
    assert ".pdf" not in out and "01_Policy" not in out
    assert "the source document" in out


@pytest.mark.parametrize("name", ["06_Rate_Tables.xlsx", "04_Claims_Desk_SOP.docx", "08_Customer_FAQ.md"])
def test_other_filenames_removed(name):
    out = to_speakable(f"Per {name} this applies")
    assert name not in out and "the source document" in out


def test_masked_ids_digit_by_digit():
    out = to_speakable("Claim CL-26-0004802 is open")
    assert "0004802" not in out
    assert re.search(r"0\W+0\W+0\W+4\W+8\W+0\W+2", out)


def test_phone_never_full():
    out = to_speakable("Call 9876543210 now")
    assert "9876543210" not in out
    assert not re.search(r"9\D*8\D*7\D*6\D*5\D*4\D*3\D*2\D*1\D*0", out)
    assert re.search(r"3\D*2\D*1\D*0", out)


def test_aadhaar_never_full():
    for raw in ("123456789012", "1234 5678 9012", "1234-5678-9012"):
        out = to_speakable(f"Aadhaar {raw} on file")
        assert not re.search(r"1\D*2\D*3\D*4\D*5\D*6\D*7\D*8\D*9\D*0\D*1\D*2", out)
        assert re.search(r"9\D*0\D*1\D*2", out)


def test_percentage_and_time_intact():
    out = to_speakable("Deductible is 40% and call by 11:40 pm.")
    assert "40%" in out or "40 percent" in out
    assert "11:40 pm" in out or "11:40 PM" in out


def test_markdown_removed():
    out = to_speakable("**Bold** and `code` and # Title\n- item one\n- item two [link](http://x.y)")
    for ch in ("**", "`", "# ", "](", "http://x.y"):
        assert ch not in out
    assert "Bold" in out and "item one" in out and "link" in out


def test_length_cap_at_sentence_boundary():
    text = " ".join(f"This is sentence number {i} about the claim." for i in range(80))
    out = to_speakable(text)
    assert len(out) <= 1650  # a full, natural spoken answer (limit raised from 600 on purpose)
    assert out.rstrip().endswith((".", "!", "?"))


def test_short_text_unchanged_semantics():
    assert to_speakable("Yes, it is covered.").strip() == "Yes, it is covered."


def test_empty_and_none_safe():
    assert to_speakable("") == ""
    assert to_speakable("   ") == ""


def test_hindi_text_preserved():
    out = to_speakable("आपका क्लेम मंज़ूर हो गया है", lang="hi-IN")
    assert "क्लेम" in out


def test_never_leaks_api_key_shaped_string():
    out = to_speakable("token gsk_abcdefghijklmnop1234567890 sk_live_abcdef1234567890")
    assert "gsk_abcdefghijklmnop1234567890" not in out
    assert "sk_live_abcdef1234567890" not in out


def test_sources_dedupe_keep_order_and_clause():
    s = ["01_Policy_Wording_Private_Car_v4.pdf, clause C8", "database: claims", "01_Policy_Wording_Private_Car_v4.pdf, clause C8", "  database: claims "]
    out = sources_for_screen(s)
    assert out == ["01_Policy_Wording_Private_Car_v4.pdf, clause C8", "database: claims"]


def test_sources_handles_empty_and_nonstring():
    assert sources_for_screen([]) == []
    assert sources_for_screen(["", None, "x"]) == ["x"]
