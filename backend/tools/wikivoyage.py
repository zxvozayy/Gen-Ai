"""MEHMET AKİF - Wikivoyage'dan şehir özeti.

Özet LLM'e mekan seçerken bağlam olarak verilir. Sayfa adı şehrin Wikidata kaydından bulunur;
Türkçe sayfa çoğu zaman kısa olduğundan yeterince uzun değilse İngilizcesi kullanılır.
"""
import json
import urllib.parse

from backend.tools.osm import CACHE_DIR, request_json, slug

WIKIDATA_API = "https://www.wikidata.org/w/api.php"
MIN_CHARS = 200      # bundan kısa giriş metni işe yaramaz
MAX_CHARS = 1500     # LLM'e gereğinden uzun metin gitmesin


def city_summary(city_wikidata: str | None, city: str) -> dict | None:
    """{"text", "lang", "title", "url"} ya da None. Önbellekte varsa oradan; hata olursa None."""
    path = CACHE_DIR / f"wikivoyage_{city_wikidata or slug(city)}.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    try:
        summary = _fetch(city_wikidata, city)
    except Exception:
        return None
    if summary:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(summary, ensure_ascii=False), encoding="utf-8")
    return summary


def _fetch(city_wikidata: str | None, city: str) -> dict | None:
    titles = _titles(city_wikidata) if city_wikidata else {"enwikivoyage": city}
    for site in ("trwikivoyage", "enwikivoyage"):
        title = titles.get(site)
        if not title:
            continue
        lang = site[:2]
        text = _intro(lang, title)
        if len(text) >= MIN_CHARS:
            return {"text": _trim(text), "lang": lang, "title": title,
                    "url": f"https://{lang}.wikivoyage.org/wiki/"
                           + urllib.parse.quote(title.replace(" ", "_"))}
    return None


def _titles(qid: str) -> dict[str, str]:
    params = {"action": "wbgetentities", "ids": qid, "props": "sitelinks",
              "sitefilter": "trwikivoyage|enwikivoyage", "format": "json"}
    data = request_json(WIKIDATA_API + "?" + urllib.parse.urlencode(params), timeout=30)
    links = data.get("entities", {}).get(qid, {}).get("sitelinks", {})
    return {site: link["title"] for site, link in links.items()}


def _intro(lang: str, title: str) -> str:
    """Sayfanın giriş bölümü, düz metin."""
    params = {"action": "query", "prop": "extracts", "exintro": 1, "explaintext": 1,
              "redirects": 1, "titles": title, "format": "json", "formatversion": 2}
    url = f"https://{lang}.wikivoyage.org/w/api.php?" + urllib.parse.urlencode(params)
    pages = request_json(url, timeout=30).get("query", {}).get("pages", [])
    return (pages[0].get("extract") or "").strip() if pages else ""


def _trim(text: str) -> str:
    """MAX_CHARS'ı aşarsa son tam cümlede keser."""
    if len(text) <= MAX_CHARS:
        return text
    cut = text[:MAX_CHARS]
    end = cut.rfind(". ")
    return cut[:end + 1] if end > MIN_CHARS else cut
