import pytest

from app.main import clean_query_str


@pytest.mark.parametrize(
    "raw,expected_tokens",
    [
        ("para niños", ["para", "niños"]),
        ("8-10", ["8-10"]),
        ("foo__bar", ["foo", "bar"]),
        ("multi---dash", ["multi-dash"]),
    ],
)
def test_clean_query_str_unicode_and_hyphen_handling(raw, expected_tokens):
    cleaned = clean_query_str(raw)
    assert cleaned.split(" ") == expected_tokens
