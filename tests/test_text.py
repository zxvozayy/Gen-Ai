"""Türkçe metin karşılaştırma."""
import pytest

from backend.agents import preference
from backend.text import fold


@pytest.mark.parametrize("written", ["İSTANBUL'DAN", "Istanbul'dan", "istanbul'dan", "İstanbul dan"])
def test_turkish_spellings_are_equal(written):
    assert fold(written) == "istanbul dan"


def test_city_written_without_turkish_letters_is_recognised():
    assert preference._city_name("BUDAPESTE") == "Budapeşte"
    assert preference._city_name("Paris") == "Paris" and preference._city_name(None) is None
