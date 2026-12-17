"""Sources externes structurées : prix / dates / contexte historiques des LLM.

Produit (re-jouable, téléchargements bruts en cache sous raw/ext/) :
  raw/ext_openrouter.json    API publique OpenRouter + instantanés Wayback Machine de la même API (modèles disparus)
  raw/ext_llmprices.json     simonw/llm-prices (data/*.json, price_history)
  raw/ext_litellm.json       LiteLLM model_prices_and_context_window.json (actuel + anciens commits)
  raw/ext_prices_other.json  pydantic/genai-prices (prices/data.json)

Aucune valeur inventée : ce qui n'est pas dans la source reste null.
Usage : python 07_scrape_price_ext.py [--refresh]   (--refresh : re-télécharge les fichiers "courants")
"""
import datetime as dt
import json
import sys

from common import RAW, dump, fetch

EXT = RAW / "ext"
EXT.mkdir(exist_ok=True)
REFRESH = "--refresh" in sys.argv
TODAY = dt.date.today().isoformat()


def jget(url, cache_name, refresh=False, pause=0.25):
    """fetch + json.loads ; None si indisponible ou JSON invalide."""
    t = fetch(url, EXT / cache_name, refresh=refresh, pause=pause)
    if not t:
        return None
    try:
        return json.loads(t)
    except ValueError:
        return None


def per_m(v):
    """Prix par token (str/float) -> $ par 1M tokens. Négatif (routeur, prix variable) ou absent -> None."""
    if v is None or v == "":
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    if x < 0:
        return None
    return round(x * 1e6, 6)


def iso_from_epoch(ts):
    if not ts:
        return None
    try:
        return dt.datetime.fromtimestamp(int(ts), dt.timezone.utc).date().isoformat()
    except (ValueError, OSError, TypeError):
        return None


# ---------------------------------------------------------------- 1. OpenRouter
OR_URL = "https://openrouter.ai/api/v1/models"
CDX_URL = ("https://web.archive.org/cdx/search/cdx?url=openrouter.ai/api/v1/models&output=json"
           "&filter=statuscode:200&collapse=timestamp:6&fl=timestamp,length,mimetype")


def or_row(m):
    mid = m.get("id")
    pr = m.get("pricing") or {}
    base, _, variant = (mid or "").partition(":")
    hf = m.get("hugging_face_id") or None
    return {
        "id": mid,
        "name": m.get("name"),
        "creator": base.split("/")[0] if "/" in base else None,
        "created": iso_from_epoch(m.get("created")),
        "contextLength": m.get("context_length"),
        "priceIn": per_m(pr.get("prompt")),
        "priceOut": per_m(pr.get("completion")),
        "isVariant": bool(variant),
        "variant": variant or None,
        "isFree": variant == "free",
        "huggingFaceId": hf,
        "openWeights": True if hf else None,  # None = inconnu (pas d'id HF), pas "fermé"
    }


def build_openrouter():
    cur = jget(OR_URL, "openrouter_models.json", refresh=REFRESH)
    cur_models = (cur or {}).get("data") or []
    rows = {}
    for m in cur_models:
        r = or_row(m)
        if m.get("is_open_weight") is True:
            r["openWeights"] = True
        r.update(status="listed", canonicalSlug=m.get("canonical_slug"),
                 expirationDate=m.get("expiration_date"), knowledgeCutoff=m.get("knowledge_cutoff"),
                 modality=(m.get("architecture") or {}).get("modality"))
        rows[r["id"]] = r

    # Instantanés Wayback (1 par mois) de la même URL d'API
    cdx = jget(CDX_URL, "wayback_cdx_openrouter.json", refresh=REFRESH, pause=1.0) or []
    stamps = [x[0] for x in cdx[1:]]
    snaps = []  # (date ISO, [modèles])
    for ts in stamps:
        j = jget(f"https://web.archive.org/web/{ts}id_/{OR_URL}", f"wayback_openrouter_{ts}.json", pause=1.5)
        data = (j or {}).get("data") if isinstance(j, dict) else None
        if not data:
            print("  wayback snapshot illisible :", ts)
            continue
        snaps.append((f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}", data))
    snaps.sort(key=lambda s: s[0])

    hist = {}
    for date, data in snaps:
        for m in data:
            r = or_row(m)
            if not r["id"]:
                continue
            h = hist.setdefault(r["id"], {"first": (date, r), "last": (date, r), "n": 0, "created": None, "hf": None,
                                          "name": None})
            h["last"] = (date, r)
            h["n"] += 1
            h["created"] = h["created"] or r["created"]
            h["hf"] = h["hf"] or r["huggingFaceId"]
            h["name"] = r["name"] or h["name"]

    last_snap = snaps[-1][0] if snaps else None
    for mid, h in hist.items():
        fd, fr = h["first"]
        ld, lr = h["last"]
        extra = {
            "firstSeenSnapshot": fd, "firstSnapshotPriceIn": fr["priceIn"], "firstSnapshotPriceOut": fr["priceOut"],
            "firstSnapshotContextLength": fr["contextLength"],
            "lastSeenSnapshot": ld, "snapshotCount": h["n"],
        }
        if mid in rows:
            rows[mid].update(extra)
        else:
            r = dict(lr)
            r["name"] = r["name"] or h["name"]
            r["created"] = r["created"] or h["created"]
            r["huggingFaceId"] = r["huggingFaceId"] or h["hf"]
            r["openWeights"] = True if r["huggingFaceId"] else None
            r.update(status="delisted", **extra)  # priceIn/priceOut/contextLength = valeurs du dernier instantané
            rows[mid] = r
    for r in rows.values():
        for k in ("firstSeenSnapshot", "firstSnapshotPriceIn", "firstSnapshotPriceOut", "firstSnapshotContextLength",
                  "lastSeenSnapshot", "snapshotCount"):
            r.setdefault(k, None)

    out = {
        "source": "OpenRouter models API (live) + Internet Archive Wayback Machine snapshots of the same API URL",
        "url": OR_URL,
        "fetched": TODAY,
        "notes": ("`created` = date the model was added to OpenRouter (not the official release date). "
                  "Prices = OpenRouter default/top route, USD per 1M tokens; negative (router/variable) prices -> null. "
                  "status=listed: present in the live API; priceIn/Out and contextLength are current. "
                  "status=delisted: absent from the live API, values come from the last Wayback snapshot where the "
                  "model appeared (lastSeenSnapshot). firstSeenSnapshot/firstSnapshotPrice* = earliest monthly "
                  "Wayback snapshot containing the id (upper bound on listing date; snapshots are roughly monthly, "
                  "with gaps in 2023-08..11, 2024-01..02, 2024-07..08). 2023 snapshots have no name/created "
                  "and their prices could include an OpenRouter markup. openWeights is true only when a "
                  "hugging_face_id / is_open_weight is given, otherwise null (unknown). "
                  f"Wayback snapshots used: {len(snaps)} ({snaps[0][0] if snaps else None} -> {last_snap}); "
                  "snapshot index: " + CDX_URL),
        "snapshots": [{"date": d, "models": len(x)} for d, x in snaps],
        "rows": sorted(rows.values(), key=lambda r: (r["status"], r["id"])),
    }
    if not cur_models:
        out["notes"] = "LIVE API NOT OBTAINED. " + out["notes"]
    dump(out, RAW / "ext_openrouter.json")
    return out


# ---------------------------------------------------------------- 2. llm-prices
LP_RAW = "https://raw.githubusercontent.com/simonw/llm-prices/main/"
LP_VENDORS_FALLBACK = ["amazon", "anthropic", "deepseek", "google", "meta-ai", "minimax", "mistral", "moonshot-ai",
                       "openai", "qwen", "typesafe", "xai"]


def build_llmprices():
    tree = jget("https://api.github.com/repos/simonw/llm-prices/git/trees/main?recursive=1", "llmprices_tree.json",
                refresh=REFRESH)
    vendors = sorted(t["path"][5:-5] for t in (tree or {}).get("tree", [])
                     if t["path"].startswith("data/") and t["path"].endswith(".json")) or LP_VENDORS_FALLBACK
    rows, missing = [], []
    for v in vendors:
        j = jget(f"{LP_RAW}data/{v}.json", f"llmprices_{v}.json", refresh=REFRESH)
        if not j:
            missing.append(v)
            continue
        for m in j.get("models", []):
            ph = m.get("price_history") or []
            # ordre chronologique : from_date null (= depuis le lancement) en premier
            ph_sorted = sorted(ph, key=lambda p: p.get("from_date") or "")
            first = ph_sorted[0] if ph_sorted else {}
            cur = None
            for p in ph_sorted:
                if (p.get("from_date") or "") <= TODAY and (p.get("to_date") is None or p["to_date"] > TODAY):
                    cur = p
            rows.append({
                "vendor": j.get("vendor", v), "id": m.get("id"), "name": m.get("name"),
                "priceHistory": ph_sorted,
                "launchPriceIn": first.get("input"), "launchPriceOut": first.get("output"),
                "launchPriceFrom": first.get("from_date"),
                "currentPriceIn": (cur or {}).get("input"), "currentPriceOut": (cur or {}).get("output"),
                "currentPriceFrom": (cur or {}).get("from_date"),
                "priceEntries": len(ph),
                "hasScheduledChange": any((p.get("from_date") or "") > TODAY for p in ph),
            })
    out = {
        "source": "simonw/llm-prices (llm-prices.com)",
        "url": "https://github.com/simonw/llm-prices/tree/main/data",
        "fetched": TODAY,
        "notes": ("USD per 1M tokens. priceHistory kept verbatim (input, output, input_cached, from_date, to_date), "
                  "sorted by from_date. launchPrice* = earliest entry; its from_date is null in the source for almost "
                  "every model (the dataset does NOT give release dates), so launchPriceFrom is usually null. "
                  "'Launch' means earliest price recorded by this dataset, which only tracks changes since 2025. "
                  "currentPrice* = entry in force on the fetch date (future-dated entries are flagged by "
                  "hasScheduledChange and not used as current). Vendors: " + ", ".join(vendors)
                  + (". NOT OBTAINED: " + ", ".join(missing) if missing else "")),
        "rows": rows,
    }
    dump(out, RAW / "ext_llmprices.json")
    return out


# ---------------------------------------------------------------- 3. LiteLLM
LL_FILE = "model_prices_and_context_window.json"
LL_URL = f"https://raw.githubusercontent.com/BerriAI/litellm/main/{LL_FILE}"
LL_KEEP = {
    "openai", "text-completion-openai", "anthropic", "gemini", "palm",
    "vertex_ai-language-models", "vertex_ai-chat-models", "vertex_ai-text-models",
    "vertex_ai-code-text-models", "vertex_ai-code-chat-models",
    "mistral", "codestral", "text-completion-codestral", "deepseek", "xai", "cohere", "cohere_chat", "ai21",
    "moonshot", "dashscope", "zai", "perplexity", "minimax", "volcengine", "aleph_alpha", "meta_llama",
    "amazon_nova", "nlp_cloud",
}
LL_MODES = {"chat", "completion", "responses", None}
# Dates de coupe : dernier commit du fichier antérieur à chaque date (1 requête API GitHub chacune, mise en cache)
LL_CUTS = (["2023-09-01", "2023-10-01", "2023-11-01", "2023-12-01"]
           + [f"{y}-{m:02d}-01" for y in (2024, 2025, 2026) for m in (1, 3, 5, 7, 9, 11)])


def ll_prices(e):
    return per_m(e.get("input_cost_per_token")), per_m(e.get("output_cost_per_token"))


def ll_keep(key, e):
    if not isinstance(e, dict) or key == "sample_spec":
        return False
    prov = e.get("litellm_provider")
    return prov in LL_KEEP and e.get("mode") in LL_MODES


def build_litellm():
    cur = jget(LL_URL, "litellm_main.json", refresh=REFRESH) or {}
    snaps, not_obtained = [], []
    seen_sha = set()
    for cut in LL_CUTS:
        if cut > TODAY:
            continue
        api = (f"https://api.github.com/repos/BerriAI/litellm/commits?path={LL_FILE}"
               f"&until={cut}T00:00:00Z&per_page=1")
        c = jget(api, f"litellm_commit_{cut}.json", pause=0.5)
        if c is None:
            (EXT / f"litellm_commit_{cut}.json").unlink(missing_ok=True)  # ne pas mettre en cache un échec (rate limit)
            not_obtained.append(cut)
            continue
        if not isinstance(c, list) or not c:
            continue  # fichier inexistant avant cette date
        sha = c[0]["sha"]
        cdate = c[0]["commit"]["committer"]["date"][:10]
        if sha in seen_sha:
            continue
        seen_sha.add(sha)
        j = jget(f"https://raw.githubusercontent.com/BerriAI/litellm/{sha}/{LL_FILE}", f"litellm_{cdate}_{sha[:8]}.json")
        if not isinstance(j, dict):
            not_obtained.append(f"{cut} (sha {sha[:8]} unreadable)")
            continue
        snaps.append({"cut": cut, "commitDate": cdate, "sha": sha, "data": j})
    snaps.sort(key=lambda s: s["commitDate"])

    hist = {}
    for s in snaps:
        for key, e in s["data"].items():
            if not ll_keep(key, e):
                continue
            pi, po = ll_prices(e)
            h = hist.setdefault(key, {"first": s, "firstE": e, "last": s, "lastE": e, "changes": []})
            h["last"], h["lastE"] = s, e
            if not h["changes"] or (h["changes"][-1]["priceIn"], h["changes"][-1]["priceOut"]) != (pi, po):
                h["changes"].append({"snapshot": s["commitDate"], "priceIn": pi, "priceOut": po})

    def base_row(key, e):
        pi, po = ll_prices(e)
        return {
            "id": key, "litellmProvider": e.get("litellm_provider"), "mode": e.get("mode"),
            "priceIn": pi, "priceOut": po,
            "priceInPerMChars": per_m(e.get("input_cost_per_character")),
            "priceOutPerMChars": per_m(e.get("output_cost_per_character")),
            "maxInputTokens": e.get("max_input_tokens"), "maxOutputTokens": e.get("max_output_tokens"),
            "maxTokens": e.get("max_tokens"),
            "deprecationDate": e.get("deprecation_date"),
        }

    rows = {}
    for key, e in cur.items():
        if ll_keep(key, e) and e.get("litellm_provider") is not None:
            r = base_row(key, e)
            r["inCurrent"] = True
            rows[key] = r
    for key, h in hist.items():
        if key not in rows:
            if key in cur and isinstance(cur[key], dict):
                continue  # existe toujours mais sous un provider/mode désormais exclu
            r = base_row(key, h["lastE"])  # valeurs du dernier instantané où l'entrée existait
            r["inCurrent"] = False
            rows[key] = r
        r = rows[key]
        fi, fo = ll_prices(h["firstE"])
        ch = list(h["changes"])
        if r["inCurrent"] and (ch[-1]["priceIn"], ch[-1]["priceOut"]) != (r["priceIn"], r["priceOut"]):
            ch.append({"snapshot": TODAY, "priceIn": r["priceIn"], "priceOut": r["priceOut"]})
        r.update(firstSeenTag=h["first"]["commitDate"], firstSeenSha=h["first"]["sha"][:10],
                 firstPriceIn=fi, firstPriceOut=fo,
                 firstMaxInputTokens=h["firstE"].get("max_input_tokens") or h["firstE"].get("max_tokens"),
                 lastSeenTag=h["last"]["commitDate"], priceChanges=ch if len(ch) > 1 else [])
    for r in rows.values():
        for k in ("firstSeenTag", "firstSeenSha", "firstPriceIn", "firstPriceOut", "firstMaxInputTokens", "lastSeenTag"):
            r.setdefault(k, None)
        r.setdefault("priceChanges", [])

    out = {
        "source": "BerriAI/litellm model_prices_and_context_window.json (main + historical commits)",
        "url": LL_URL,
        "fetched": TODAY,
        "notes": ("USD per 1M tokens (input_cost_per_token x 1e6). Only first-party providers kept: "
                  + ", ".join(sorted(LL_KEEP)) + "; modes chat/completion/responses. "
                  "inCurrent=false: entry removed from main since, values from the last historical snapshot "
                  "containing it (lastSeenTag). firstSeenTag = commit date of the earliest sampled snapshot "
                  "containing the id (snapshots = last commit of the file before each cut date; not git tags), so it is "
                  "an upper bound on when LiteLLM added the model, NOT a release date; firstPriceIn/Out = price in "
                  "that snapshot. Models already present in the earliest snapshot were launched before it: their "
                  "firstPrice is the price at that date, not necessarily the launch price. priceChanges lists the "
                  "distinct (in,out) pairs observed across snapshots (granularity ~2 months). Values are verbatim "
                  "from LiteLLM, including its own mistakes in early snapshots (e.g. text-davinci-003 at $2/M "
                  "instead of the official $20/M; claude-2 / claude-instant-1 at 11.02/32.68 and 1.63/5.51 in "
                  "2023-09). Character-priced Vertex/PaLM entries have priceIn null and "
                  "priceInPerMChars set. LiteLLM is community-maintained: occasional errors. Snapshots: "
                  + ", ".join(f"{s['commitDate']}@{s['sha'][:8]}" for s in snaps)
                  + (". NOT OBTAINED cuts: " + ", ".join(not_obtained) if not_obtained else "")),
        "snapshots": [{"cut": s["cut"], "commitDate": s["commitDate"], "sha": s["sha"],
                       "url": f"https://raw.githubusercontent.com/BerriAI/litellm/{s['sha']}/{LL_FILE}",
                       "entries": len(s["data"])} for s in snaps],
        "rows": sorted(rows.values(), key=lambda r: (str(r["litellmProvider"]), r["id"])),
    }
    if not cur:
        out["notes"] = "CURRENT FILE NOT OBTAINED. " + out["notes"]
    dump(out, RAW / "ext_litellm.json")
    return out


# ---------------------------------------------------------------- 4. pydantic/genai-prices
GP_URL = "https://raw.githubusercontent.com/pydantic/genai-prices/main/prices/data.json"
GP_SKIP_PREFIX = ("openrouter", "huggingface_", "aws", "azure")  # revendeurs / doublons


def gp_base(v):
    """Prix genai-prices : nombre, ou {base, tiers:[...]} -> (base, a_des_paliers)."""
    if isinstance(v, dict):
        return v.get("base"), bool(v.get("tiers"))
    return v, False


def build_other():
    j = jget(GP_URL, "genai_prices_data.json", refresh=REFRESH)
    rows = []
    for prov in j or []:
        pid = prov.get("id", "")
        if pid.startswith(GP_SKIP_PREFIX):
            continue
        for m in prov.get("models", []):
            pr = m.get("prices")
            entries = pr if isinstance(pr, list) else [{"prices": pr}]
            ph = []
            for e in entries:
                p = e.get("prices") or {}
                cons = e.get("constraint") or {}
                pin, t1 = gp_base(p.get("input_mtok"))
                pout, t2 = gp_base(p.get("output_mtok"))
                ph.append({"from_date": cons.get("start_date"), "input": pin, "output": pout,
                           "tiered": t1 or t2,
                           "otherConstraint": {k: v for k, v in cons.items() if k != "start_date"} or None})
            dated = [p for p in ph if not p["otherConstraint"]]
            dated.sort(key=lambda p: p["from_date"] or "")
            first = dated[0] if dated else {}
            cur = None
            for p in dated:
                if (p["from_date"] or "") <= TODAY:
                    cur = p
            rows.append({
                "provider": pid, "id": m.get("id"), "name": m.get("name"),
                "contextWindow": m.get("context_window"),
                "deprecated": m.get("deprecated"),
                "priceHistory": ph,
                "launchPriceIn": first.get("input"), "launchPriceOut": first.get("output"),
                "launchPriceFrom": first.get("from_date"),
                "currentPriceIn": (cur or {}).get("input"), "currentPriceOut": (cur or {}).get("output"),
                "currentPriceFrom": (cur or {}).get("from_date"),
                "priceComments": m.get("price_comments"),
            })
    out = {
        "source": "pydantic/genai-prices prices/data.json",
        "url": GP_URL,
        "fetched": TODAY,
        "notes": ("USD per 1M tokens (input_mtok/output_mtok; for tiered prices the base tier is taken and "
                  "tiered=true). priceHistory: the entry with from_date null is the default/original price, entries "
                  "with from_date come from `constraint.start_date` (dated price changes); entries with another "
                  "constraint (e.g. time_of_day) are kept in priceHistory with otherConstraint but ignored for "
                  "launch/current. No release dates in this source; few models have dated history. "
                  "Providers skipped (resellers/duplicates): openrouter, huggingface_*, aws, azure. "
                  "Other candidates looked at and not ingested: tokencanopy/price and "
                  "sophie-nguyenthuthuy/llm-pricing-history (history starts only 2026-08/09), AgentOps tokencost "
                  "(derived from LiteLLM)."
                  + ("" if j else " NOT OBTAINED.")),
        "rows": rows,
    }
    dump(out, RAW / "ext_prices_other.json")
    return out


if __name__ == "__main__":
    for name, fn in (("openrouter", build_openrouter), ("llmprices", build_llmprices),
                     ("litellm", build_litellm), ("other", build_other)):
        o = fn()
        print(f"{name}: {len(o['rows'])} lignes")
