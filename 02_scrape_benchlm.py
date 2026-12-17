"""BenchLM : score composite cross-ère + prix de liste, et date de sortie via la page de chaque modèle.

Sources
  - https://benchlm.ai/llm-price-performance  (__NEXT_DATA__ : chartCatalog.models / scores.overall)
  - https://benchlm.ai/models/<slug>          (JSON-LD datePublished)
Sortie : raw/benchlm.json      Usage : python 02_scrape_benchlm.py [--refresh]
"""
import datetime, json, re, sys
from concurrent.futures import ThreadPoolExecutor
from common import RAW, fetch, next_data, dump

REFRESH = "--refresh" in sys.argv
BASE = "https://benchlm.ai"


def model_page(slug: str):
    html = fetch(f"{BASE}/models/{slug}", RAW / "benchlm_models" / f"{slug}.html", REFRESH)
    info = {"release": None, "ctx": None}
    if not html:
        return info
    m = re.search(r'"datePublished":"(\d{4}-\d{2}-\d{2})"', html)
    if m:
        info["release"] = m.group(1)
    nd = next_data(html)
    if nd:
        info["_pp"] = nd.get("props", {}).get("pageProps", {})
    return info


def find_key(o, names, depth=0):
    """Cherche récursivement la première valeur scalaire sous l'une des clés données."""
    if depth > 6:
        return None
    if isinstance(o, dict):
        for k, v in o.items():
            if k in names and isinstance(v, (int, float, str)) and v not in ("", None):
                return v
        for v in o.values():
            r = find_key(v, names, depth + 1)
            if r is not None:
                return r
    elif isinstance(o, list):
        for v in o[:50]:
            r = find_key(v, names, depth + 1)
            if r is not None:
                return r
    return None


def main():
    nd = next_data(fetch(f"{BASE}/llm-price-performance", RAW / "benchlm.html", REFRESH))
    pp = nd["props"]["pageProps"]
    cat = pp["chartCatalog"]
    scores = {s[0]: (s[1], s[2] if len(s) > 2 else None) for s in cat["scores"]["overall"]}
    slugs = list(cat["models"])
    with ThreadPoolExecutor(4) as ex:
        pages = dict(zip(slugs, ex.map(model_page, slugs)))
    out = []
    for slug, m in cat["models"].items():
        p = pages[slug]
        ppm = p.pop("_pp", {})
        ctx = find_key(ppm, {"contextWindow", "contextWindowTokens", "contextLength"})
        out.append({
            "slug": slug, "model": m["model"], "creator": m["creator"], "family": m.get("familyKey"),
            "open": {"Proprietary": False, "Open Weight": True, "Open Source": True}.get(m.get("sourceType")),
            "sourceType": m.get("sourceType"),
            "priceIn": m.get("inputPrice"), "priceOut": m.get("outputPrice"),
            "benchlm": scores.get(slug, (None, None))[0], "scoreStatus": scores.get(slug, (None, None))[1],
            "release": p["release"], "ctx": ctx if isinstance(ctx, (int, float)) else None,
        })
    dump({"fetched": datetime.date.today().isoformat(), "pricingAsOf": pp.get("pricingAsOfIso"), "rows": out},
         RAW / "benchlm.json")
    print(f"benchlm.json : {len(out)} modèles | score: {sum(r['benchlm'] is not None for r in out)} "
          f"| date: {sum(r['release'] is not None for r in out)} | ctx: {sum(r['ctx'] is not None for r in out)}")
    print("sourceType:", sorted({str(r['sourceType']) for r in out}))
    print("sans date:", [r["slug"] for r in out if not r["release"]])
    # aide au débogage : structure d'une page modèle
    one = next_data(fetch(f"{BASE}/models/{slugs[0]}", RAW / "benchlm_models" / f"{slugs[0]}.html"))
    ppm = one["props"]["pageProps"]
    print("pageProps modèle:", {k: (type(v).__name__, list(v)[:40] if isinstance(v, dict) else None) for k, v in ppm.items()})


if __name__ == "__main__":
    main()
