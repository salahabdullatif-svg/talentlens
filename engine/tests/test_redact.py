from talentlens_engine.privacy.redact import Sanitizer


def test_identifiers_are_tokenized_and_restorable():
    text = (
        "Email: rana.haddad@example.com, phone +961 3 123 456, "
        "هاتف ٠٥٠١٢٣٤٥٦٧, profile https://example.com/in/rana. Worked 2015 - 2019 at Acme."
    )
    s = Sanitizer().sanitize(text)
    assert "rana.haddad@example.com" not in s.text
    assert "+961 3 123 456" not in s.text
    assert "٠٥٠١٢٣٤٥٦٧" not in s.text
    assert "https://example.com/in/rana" not in s.text
    assert "2015 - 2019" in s.text  # dates are not phone numbers
    assert "[[EMAIL_1]]" in s.text and "[[PHONE_1]]" in s.text and "[[PHONE_2]]" in s.text
    assert s.restore(s.text) == text


def test_known_identity_values_including_arabic_names():
    s = Sanitizer().sanitize(
        "رنا حداد مهندسة بيانات. Rana Haddad led the team; رنا حداد presented.",
        {"name": ["رنا حداد", "Rana Haddad"]},
    )
    assert "رنا" not in s.text and "Rana" not in s.text
    arabic_token = next(t for t, v in s.mapping.items() if v == "رنا حداد")
    assert s.text.count(arabic_token) == 2 and len(s.mapping) == 2


def test_same_value_gets_same_token():
    s = Sanitizer().sanitize("a@b.co then a@b.co and c@d.co")
    assert s.text == "[[EMAIL_1]] then [[EMAIL_1]] and [[EMAIL_2]]"
