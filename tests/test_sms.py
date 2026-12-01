import pytest

from app.sms import normalize_gh_phone


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("024 123 4567", "+233241234567"),
        ("0241234567", "+233241234567"),
        ("+233 24 123 4567", "+233241234567"),
    ],
)
def test_normalize_gh_phone(raw: str, expected: str) -> None:
    assert normalize_gh_phone(raw) == expected


@pytest.mark.parametrize("raw", ["024abc1234567", "0121234567", "02412345", "+2332412345678"])
def test_normalize_gh_phone_rejects_invalid_numbers(raw: str) -> None:
    with pytest.raises(ValueError):
        normalize_gh_phone(raw)
