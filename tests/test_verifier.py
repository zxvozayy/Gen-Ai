"""Doğrulama ajanı: satıcı fiyatı tutuyor mu, linkler doğru mu."""
import pytest

from backend.agents import preference, travel, verifier
from backend.tools import serpapi


def _setup(monkeypatch, seller_price):
    request = preference._mock()
    offers = travel._read_offers(travel.EXAMPLE)
    offers = [o.model_copy(update={"source": o.source.model_copy(update={"mode": "live"})}) for o in offers]
    monkeypatch.setenv("MODE", "live")
    found = {"sellers": [("Havayolu", seller_price)], "typical": (100, 300), "url": "https://google/x"}
    monkeypatch.setattr(serpapi, "seller_prices", lambda req, offer: found)
    return request, offers


@pytest.mark.parametrize("price, status", [(220.0, "ok"), (228.0, "ok"), (300.0, "differs")])
def test_seller_price_is_compared(monkeypatch, price, status):
    request, offers = _setup(monkeypatch, price)               # F1 fiyatı 220
    check = verifier.run(request, offers, ["F1", "H1"])
    assert check.status == status and check.links[0].url == "https://google/x"


def test_cached_data_is_not_called_verified():
    request = preference._mock()
    check = verifier.run(request, travel._read_offers(travel.EXAMPLE), ["F1", "H1"])
    assert check.status == "unchecked"
    assert "/esb/fco/270312/270316/?adults=1" in check.links[0].url
