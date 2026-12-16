from datetime import date

from talentlens_engine.text.arabic import match_key, name_skeleton, normalize_arabic
from talentlens_engine.text.dates import YearMonth, parse_date
from talentlens_engine.text.language import detect_language


def test_arabic_normalization():
    assert normalize_arabic("أحمد إبراهيم آمنة") == "احمد ابراهيم امنه"
    assert normalize_arabic("مُهَنْدِسـة") == "مهندسه"
    assert normalize_arabic("مصطفى") == "مصطفي"
    assert match_key("  Café  ١٢٣ ") == "cafe 123"
    assert match_key("ز\u200bيد") == "زيد"


def test_name_skeleton_matches_across_scripts_and_spellings():
    a = name_skeleton("محمد الحسيني")
    assert a == name_skeleton("Mohammad Al-Husseini") == name_skeleton("Muhammed Husseini")
    assert name_skeleton("Rana Haddad") == name_skeleton("رنا حداد")
    assert name_skeleton("Rana Haddad") != name_skeleton("Rami Haddad")


def test_dates():
    today = date(2026, 12, 1)
    assert parse_date("03/2019") == YearMonth(2019, 3)
    assert parse_date("2019-11") == YearMonth(2019, 11)
    assert parse_date("March 2019") == YearMonth(2019, 3)
    assert parse_date("sept. 2020") == YearMonth(2020, 9)
    assert parse_date("février 2018") == YearMonth(2018, 2)
    assert parse_date("آذار ٢٠١٩") == YearMonth(2019, 3)
    assert parse_date("أيلول 2015") == YearMonth(2015, 9)
    assert parse_date("يناير 2021") == YearMonth(2021, 1)
    assert parse_date("2017") == YearMonth(2017, None)
    assert parse_date("Present", today) == YearMonth(2026, 12)
    assert parse_date("حتى الآن", today) == YearMonth(2026, 12)
    assert parse_date("aujourd'hui", today) == YearMonth(2026, 12)
    assert parse_date("no date here") is None


def test_language_detection():
    assert (
        detect_language("Senior data engineer with experience in Python and the cloud.").primary
        == "en"
    )
    assert (
        detect_language(
            "Ingénieur logiciel avec une expérience de gestion des projets depuis 2015."
        ).primary
        == "fr"
    )
    info = detect_language("مهندس بيانات أول مع خبرة في بايثون والحوسبة السحابية لمدة سبع سنوات")
    assert info.primary == "ar" and info.languages == ["ar"]
    mixed = detect_language(
        "مهندس بيانات في شركة كبرى - Senior Data Engineer, Python, SQL, Spark and Airflow"
    )
    assert set(mixed.languages) == {"ar", "en"}
    assert detect_language("12").primary == "unknown"
