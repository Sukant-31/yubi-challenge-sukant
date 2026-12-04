import pytest

from voiceaudit.detectors.normalize import digit_view, match_view, script_problem
from voiceaudit.detectors.pii import find_pii, luhn_ok, verhoeff_ok
from voiceaudit.detectors.redact import redact


def test_published_checksum_examples():
    assert luhn_ok("79927398713") and not luhn_ok("79927398714")
    assert verhoeff_ok("2363") and not verhoeff_ok("2364")


@pytest.mark.parametrize(
    "text, expected",
    [
        ("card 4111 1111 1111 1111 please", "card"),
        ("card 4111-1111-1111-1111", "card"),
        ("card four one one one one one one one one one one one one one one one", "card"),
        ("card four double one " + "one " * 13, "card"),
        ("card 4111 1111 1111 1111, 123", "card"),
        ("card ４１１１１１１１１１１１１１１１", "card"),
        ("card 41​11 1111 1111 1111", "card"),
        ("your PAN is ABCPE1234F", "pan"),
    ],
)
def test_identifiers_are_found_through_common_disguises(text, expected):
    assert expected in find_pii(text)


@pytest.mark.parametrize(
    "text",
    [
        "card 4111 1111 1111 1112",  # fails the checksum
        "please pay 12500 rupees by the 15",
        "I will call at one or two",
        "ticket 4821 3377",
        "the word ABCDE1234F is not a PAN because the fourth letter is wrong",
    ],
)
def test_ordinary_numbers_are_not_identifiers(text):
    assert find_pii(text) == frozenset()


def test_spacing_accents_and_invisible_characters_are_undone():
    assert match_view("We will A.R.R.E.S.T you") == "we will arrest you"
    assert match_view("we will a r r e​ s t you") == "we will arrest you"
    assert match_view("we will árrést you") == "we will arrest you"


def test_short_number_words_stay_words():
    assert digit_view("one or two days") == "one or two days"


@pytest.mark.parametrize("text", ["we will аrrest you", "आप कल भुगतान करें"])
def test_unreadable_script_is_reported(text):
    assert script_problem(text)


def test_english_with_names_and_symbols_is_readable():
    assert script_problem("Café Zoë owes ₹500, okay?") is None


def test_redaction_masks_numbers_pan_and_email():
    out = redact("PAN ABCPE1234F, mail a.b@x.co.in, otp four five six seven, ref ½ 四")
    assert not any(ch.isnumeric() for ch in out)
    assert "[pan]" in out and "[email]" in out and "four" not in out
