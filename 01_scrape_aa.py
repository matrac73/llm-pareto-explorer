"""Artificial Analysis : leaderboard des endpoints (modèle × fournisseur × effort) + liste des modèles + dates de sortie.

Sources
  - https://artificialanalysis.ai/embed/llm-performance-leaderboard  (iframe du Space Hugging Face) -> `initialRows`
  - https://artificialanalysis.ai/leaderboards/models                -> `initialModels` (GPQA mesuré, modèles sans endpoint)
  - https://artificialanalysis.ai/models/<slug>                      -> `releaseDate`
Les pages sont rendues côté serveur : les données sont dans le payload RSC, pas besoin de navigateur.
Sortie : raw/aa.json      Usage : python 01_scrape_aa.py [--refresh]
"""
import datetime, re, sys
from concurrent.futures import ThreadPoolExecutor
from common import RAW, fetch, flight_text, json_after, dump

REFRESH = "--refresh" in sys.argv
BASE = "https://artificialanalysis.ai"
EFFORTS = {"minimal", "none", "low", "medium", "high", "xhigh", "max", "non-reasoning", "reasoning", "thinking"}


def split_label(label: str):
    """'GLM-5.3-Flash (max) (FP4, ULTRA)' -> ('GLM-5.3-Flash', 'max', 'FP4, ULTRA')."""
    effort, variants = None, []
    name = label
    while True:
        m = re.search(r"\s*\(([^()]*)\)\s*$", name)
        if m:
            name = name[:m.start()]
            for part in [p.strip() for p in m.group(1).split(",")]:
                if part.lower() in EFFORTS and effort is None:
                    effort = part.lower()
                elif part:
                    variants.insert(0, part)
            continue
        m = re.search(r"\s+(AI Studio|Vertex|Base)$", name)  # 'Gemini 4 Argon (high) Vertex'
        if m:
            variants.insert(0, m.group(1))
            name = name[:m.start()]
            continue
        break
    return name.strip(), effort, ", ".join(variants) or None


def release_date(slug: str):
    html = fetch(f"{BASE}/models/{slug}", RAW / "aa_models" / f"{slug}.html", REFRESH)
    if not html:
        return None
    m = re.search(r'currentRelease\\?":\{\\?"slug\\?":\\?"' + re.escape(slug) + r'\\?".{0,200}?releaseDate\\?":\\?"(\d{4}-\d{2}-\d{2})', html)
    if m:
        return m.group(1)
    m = re.search(r"was released on ([A-Z][a-z]+ \d{1,2}, \d{4})", html)
    if m:
        return datetime.datetime.strptime(m.group(1), "%B %d, %Y").date().isoformat()
    return None


def main():
    emb = flight_text(fetch(f"{BASE}/embed/llm-performance-leaderboard", RAW / "aa_embed.html", REFRESH))
    mod = flight_text(fetch(f"{BASE}/leaderboards/models", RAW / "aa_models.html", REFRESH))
    rows = json_after(emb, "initialRows")
    models = json_after(mod, "initialModels")
    m_ver = re.search(r"Intelligence Index (v[\d.]+)", mod)
    print(f"endpoints: {len(rows)} | modèles: {len(models)} | index {m_ver.group(1) if m_ver else '?'}")

    by_short = {m["shortName"]: m for m in models}
    rel_name = {m["release"]["slug"]: m["release"]["name"] for m in models if m.get("release")}

    slugs = sorted({r["model"]["release"]["slug"] for r in rows} | set(rel_name))
    with ThreadPoolExecutor(4) as ex:
        dates = dict(zip(slugs, ex.map(release_date, slugs)))
    print(f"dates de sortie: {sum(v is not None for v in dates.values())}/{len(slugs)}")

    out, seen_short = [], set()
    for r in rows:
        model, effort, variant = split_label(r["label"])
        short = re.sub(r"\s*\((?![^()]*\b(?:%s)\b)[^()]*\)\s*$" % "|".join(EFFORTS), "", r["label"])  # label sans variante
        mm = by_short.get(short) or by_short.get(r["label"]) or by_short.get(f"{model} ({effort})" if effort else model)
        if mm:
            seen_short.add(mm["shortName"])
        slug = r["model"]["release"]["slug"]
        perf, pr = r.get("performance") or {}, r.get("pricing") or {}
        t = perf.get("intelligenceIndexTimePerTask")
        e = perf.get("endpointErrorRate")
        out.append({
            "aaLabel": r["label"], "model": model, "effort": effort, "variant": variant,
            "family": rel_name.get(slug) or model, "releaseSlug": slug,
            "creator": r["model"]["creator"]["name"], "provider": r["host"]["name"], "hasEndpoint": True,
            "release": dates.get(slug), "open": r["model"].get("isOpenWeights"),
            "ctx": (r.get("features") or {}).get("contextWindowTokens"),
            "aa5": r["model"].get("intelligenceIndex"),
            "gpqaAA": ((mm or {}).get("scores") or {}).get("gpqa-diamond"),
            "costTask": pr.get("costPerTask"), "timeTaskSec": t,
            "ttft": perf.get("timeToFirstAnswerToken"), "ttftRaw": perf.get("timeToFirstToken"),
            "errRate": None if e is None else e * 100,
            "priceIn": pr.get("price1mInputTokens"), "priceOut": pr.get("price1mOutputTokens"),
            "deprecated": r["model"].get("deprecated"),
        })
    # Modèles listés sur /leaderboards/models mais sans endpoint mesuré dans le leaderboard fournisseurs
    for m in models:
        if m["shortName"] in seen_short:
            continue
        model, effort, variant = split_label(m["shortName"])
        slug = (m.get("release") or {}).get("slug")
        out.append({
            "aaLabel": m["shortName"], "model": model, "effort": effort, "variant": variant,
            "family": rel_name.get(slug) or model, "releaseSlug": slug,
            "creator": m["modelCreatorName"], "provider": None, "hasEndpoint": False,
            "release": dates.get(slug), "open": m.get("isOpenWeights"), "ctx": m.get("contextWindowTokens"),
            "aa5": m.get("intelligenceIndex"), "gpqaAA": (m.get("scores") or {}).get("gpqa-diamond"),
            "costTask": m.get("intelligenceIndexCostPerTask"), "timeTaskSec": m.get("intelligenceIndexTimePerTask"),
            "ttft": m.get("timeToFirstAnswerToken"), "ttftRaw": m.get("timeToFirstToken"), "errRate": None,
            "priceIn": m.get("price1mInputTokens"), "priceOut": m.get("price1mOutputTokens"),
            "deprecated": m.get("deprecated"),
        })
    dump({"fetched": datetime.date.today().isoformat(), "indexVersion": m_ver.group(1) if m_ver else None, "rows": out},
         RAW / "aa.json")
    n_ep = sum(r["hasEndpoint"] for r in out)
    print(f"aa.json : {len(out)} lignes ({n_ep} endpoints + {len(out) - n_ep} modèles sans endpoint)")
    print("sans date :", sorted({r['releaseSlug'] for r in out if not r['release']}))


if __name__ == "__main__":
    main()
