import os

import pytest

from backend import cities

os.environ["MODE"] = "mock"   # testler internete ve LLM'e bağlı olmasın


@pytest.fixture(autouse=True)
def only_repo_cities(monkeypatch, tmp_path):
    """Testlerde bilinmeyen şehir internette aranmaz, bilgisayarda sonradan eklenenler de sayılmaz."""
    monkeypatch.setattr(cities, "discover", lambda name: None)
    monkeypatch.setattr(cities, "EXTRA", tmp_path / "cities_extra.json")
    cities.all_cities.cache_clear()
    cities._names.cache_clear()
    yield
    cities.all_cities.cache_clear()
    cities._names.cache_clear()
