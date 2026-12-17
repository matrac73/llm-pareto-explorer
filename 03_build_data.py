"""Fusionne AA + BenchLM + archives 2022→2026 en data.json (un record par endpoint ou par modèle d'archive).

Entrées : raw/aa.json, raw/benchlm.json, raw/archives_*.json (recherche web, une source par champ)
Sortie  : data.json      Usage : python 03_build_data.py
"""
import collections, datetime, glob, json, re
from common import ROOT, RAW, slugify, dump

import catalog
import ext_merge
from history import keep_rows

ERA_AA, ERA_ARCH = "Leaderboard AA", "Archives historiques"

# Harmonisation des noms de labos entre sources (AA sert de référence)
CREATOR = {"Z.AI": "Z AI", "Zhipu": "Z AI", "Zhipu AI": "Z AI", "Moonshot AI": "Kimi", "Moonshot": "Kimi",
           "Thinking Machines Lab": "Thinking Machines", "LiquidAI": "Liquid AI", "SpaceXAI": "xAI",
           "Mistral AI": "Mistral", "Alibaba Cloud": "Alibaba", "Google DeepMind": "Google"}
# Fournisseur d'API -> labo dont il est la plateforme maison (sinon : même nom = créateur)
HOUSE = {"Alibaba Cloud": "Alibaba", "Zai": "Z AI", "Amazon Bedrock": "Amazon", "Microsoft Azure": "Microsoft",
         "SpaceXAI": "xAI", "Agnes AI": "Sapiens AI", "Google": "Google"}
# Dates/prix confirmés par l'utilisateur (date de disponibilité générale) : priment sur AA/BenchLM
VERIFIED = {
    "Claude Fable 5.2": ("2026-11-09", 8, 40), "GPT-6.3 Astra": ("2026-12-11", 8, 40),
    "Gemini 4 Neon": ("2026-11-18", 3, 15), "Gemini 4 Carbon": ("2026-11-10", 4, 20),
    "Gemini 4 Hydrogen": ("2026-11-12", 1.5, 7.5), "Gemini 4 Argon": ("2026-10-13", 4, 20),
    "GPT-6 Astra": ("2026-09-03", 10, 50), "Claude Opus 5.5": (None, 4, 20),
}
# Champs que la recherche web n'a pu citer que de mémoire, sans page à l'appui
UNVERIFIED = {
    "GLM-4.7": ["ctx"], "MiniMax M2": ["ctx"], "GPT-3.5 Turbo": ["ctx"], "Claude 3.5 Haiku": ["ctx"],
    "Gemini 2.5 Flash-Lite": ["ctx"], "Gemini 1.5 Flash": ["priceOut"],
}
# Rapprochements de noms qui ne se déduisent pas de la normalisation
ALIAS = {
    "qwen35397ba17b": "qwen35397b", "tencenthy4": "hy4", "tencenthy4flash": "hy4flash",
    "deepseekv4pro0813": "deepseekv4pro", "mistralmedium35128b": "mistralmedium35",
    "claude4sonnet": "claudesonnet4", "claude4opus": "claudeopus4", "claude41opus": "claudeopus41",
    "claude35sonnetjune2024": "claude35sonnet", "claude35sonnet20240620": "claude35sonnet",
    "gpt35turbo0301": "gpt35turbo", "gpt48k": "gpt4", "llama31405binstruct": "llama31405b",
    "llama3370binstruct": "llama3370b", "deepseekr1": "deepseekr1", "qwen3235ba22b": "qwen3235b",
    "kimik2instruct": "kimik2", "kimik20711": "kimik2",
}


def key(name: str, strip_status: bool = False) -> str:
    s = name.lower()
    if strip_status:
        s = re.sub(r"\b(preview|experimental|exp)\b", " ", s)
    s = re.sub(r"[^a-z0-9]+", "", s)
    return ALIAS.get(s, s)


def canon(c):
    return CREATOR.get(c) or ext_merge.LABS.get((c or "").strip().lower()) or c


def num(v, nd=4):
    return None if v is None else round(float(v), nd)


def blended(i, o):
    return None if i is None or o is None else round((3 * i + o) / 4, 4)


def main():
    aa_raw = json.load(open(RAW / "aa.json", encoding="utf-8"))
    bl_raw = json.load(open(RAW / "benchlm.json", encoding="utf-8"))
    # Lignes du jour + toutes celles vues lors des relevés précédents (rien n'est perdu quand une source retire un modèle)
    for r in aa_raw["rows"]:
        r["_ver"] = (aa_raw["indexVersion"] or "v5").lstrip("v").split(".")[0]
    aa_raw["rows"] = keep_rows("aa", aa_raw["rows"], lambda r: f"{r['aaLabel']}|{r['provider']}", aa_raw["fetched"])
    ver = max(int(r["_ver"]) for r in aa_raw["rows"])
    for r in aa_raw["rows"]:
        if int(r["_ver"]) != ver:                  # note sur une ancienne échelle de l'index : non comparable
            r["aa5"] = r["costTask"] = r["timeTaskSec"] = None
    bl_raw["rows"] = keep_rows("benchlm", bl_raw["rows"], lambda r: r["model"], bl_raw["fetched"])
    log = collections.defaultdict(list)
    # Archives web : les trois lots d'origine d'abord, puis les lots complémentaires (qui ne font que compléter les vides
    # d'un modèle déjà présent)
    arch, seen_arch = [], {}
    first = ["archives_anthropic_google.json", "archives_openai_xai.json", "archives_open_labs.json"]
    files = [RAW / f for f in first] + sorted(f for f in RAW.glob("archives_*.json") if f.name not in first)
    for f in files:
        d = json.load(open(f, encoding="utf-8"))
        for a in (d["records"] if isinstance(d, dict) else d):
            if not a.get("model"):
                continue
            k = key(a["model"])
            if k in seen_arch:
                old = seen_arch[k]
                for fld in ("release", "priceIn", "priceOut", "mmlu", "gpqa", "ctx", "open"):
                    if old.get(fld) is None and a.get(fld) is not None:
                        old[fld] = a[fld]
                        if fld == "release":
                            old["dateExact"] = a.get("dateExact")
                        (old.setdefault("sources", {}) or {}).update({fld: (a.get("sources") or {}).get(fld)})
                        log["vides d'archives comblés par les lots complémentaires"].append(f"{a['model']}.{fld}")
                continue
            seen_arch[k] = a
            arch.append(a)

    # ---------- BenchLM indexé par nom
    bl_exact, bl_loose = {}, {}
    for b in bl_raw["rows"]:
        b["creator"] = canon(b["creator"])
        b["_used"] = False
        bl_exact[key(b["model"])] = b
    for b in bl_raw["rows"]:
        bl_loose.setdefault(key(b["model"], True), b)

    def bl_find(name):
        # repli « sans preview » uniquement côté AA : "Gemini 3.1 Pro Preview" (AA) -> "Gemini 3.1 Pro" (BenchLM)
        return bl_exact.get(key(name)) or bl_exact.get(key(name, True))

    # ---------- 1. Leaderboard AA
    recs = []
    for r in aa_raw["rows"]:
        creator = canon(r["creator"])
        prov = r["provider"]
        b = bl_find(r["model"])
        if b:
            b["_used"] = True
        label = r["model"] + (f" ({r['effort']})" if r["effort"] else "") + (f" [{r['variant']}]" if r["variant"] else "")
        rec = {
            "model": r["model"], "label": label, "effort": r["effort"], "variant": r["variant"], "family": r["family"],
            "creator": creator, "provider": prov,
            "firstParty": None if prov is None else HOUSE.get(prov, prov) == creator,
            "release": r["release"], "dateExact": True, "dateNote": None, "open": r["open"], "ctx": r["ctx"],
            "era": ERA_AA, "sources": ["AA"] + (["BenchLM"] if b else []),
            "aa5": num(r["aa5"], 2), "benchlm": b["benchlm"] if b else None, "mmlu": None,
            "gpqa": num(r["gpqaAA"] * 100, 1) if r["gpqaAA"] is not None else None,
            "gpqaSrc": "AA (mesuré)" if r["gpqaAA"] is not None else None,
            "costTask": num(r["costTask"]), "timeTask": num(r["timeTaskSec"] / 60, 2) if r["timeTaskSec"] else None,
            "ttft": num(r["ttft"], 2), "errRate": num(r["errRate"], 2),
            "priceIn": num(r["priceIn"]), "priceOut": num(r["priceOut"]), "priceNote": "prix de l'endpoint (AA)",
            "_hasEndpoint": r["hasEndpoint"], "off": r["_last"] if r["_last"] < aa_raw["fetched"] else None,
        }
        if prov is None and rec["priceIn"] is None and b and b["priceOut"] is not None:
            rec.update(priceIn=num(b["priceIn"]), priceOut=num(b["priceOut"]), priceNote="prix de liste (BenchLM)")
        if b and b["release"] and b["release"] != r["release"]:
            log["écarts de date AA vs BenchLM"].append(f"{r['model']}: AA {r['release']} / BenchLM {b['release']}")
        recs.append(rec)

    # ---------- 2. Archives : recherche web + modèles BenchLM absents du leaderboard AA
    pool = {}
    for a in arch:
        for f in UNVERIFIED.get(a["model"], ()):   # « n'invente rien » : valeur citée de mémoire -> vide
            if a.get(f) is not None:
                log["valeurs de mémoire non vérifiées mises à vide"].append(f"{a['model']}.{f} = {a[f]}")
                a[f] = None
        k = key(a["model"])
        pool[k] = {
            "model": a["model"], "label": a["model"], "effort": None, "variant": None, "family": a["model"],
            "creator": canon(a["creator"]), "provider": canon(a["creator"]), "firstParty": True,
            "release": a.get("release"), "dateExact": bool(a.get("dateExact")) if a.get("release") else None, "dateNote": None,
            "open": a.get("open"), "ctx": a.get("ctx"), "era": ERA_ARCH, "sources": ["Archives"],
            "aa5": None, "benchlm": None, "mmlu": num(a.get("mmlu"), 1), "gpqa": num(a.get("gpqa"), 1),
            "gpqaSrc": "éditeur" if a.get("gpqa") is not None else None,
            "costTask": None, "timeTask": None, "ttft": None, "errRate": None,
            "priceIn": num(a.get("priceIn")), "priceOut": num(a.get("priceOut")),
            "priceNote": "prix de lancement (éditeur)" if a.get("priceOut") is not None else None,
            "refs": {k2: v for k2, v in (a.get("sources") or {}).items() if v}, "notes": a.get("notes") or None,
        }
    # repli « sans preview » côté archives, seulement si l'archive n'a pas déjà son homonyme exact dans BenchLM
    pool_loose = {key(p["model"], True): p for k0, p in pool.items() if k0 not in bl_exact}
    for b in bl_raw["rows"]:
        if b["_used"]:
            continue
        k = key(b["model"])
        p = pool.get(k) or pool_loose.get(k)
        if p:
            p["benchlm"] = b["benchlm"]
            p["sources"].append("BenchLM")
            if p["priceOut"] is None and b["priceOut"] is not None:
                p.update(priceIn=num(b["priceIn"]), priceOut=num(b["priceOut"]), priceNote=f"prix de liste (BenchLM, {bl_raw['pricingAsOf']})")
            if not p["release"]:
                p.update(release=b["release"], dateExact=not b["release"].endswith("-01"))
            elif b["release"] != p["release"]:
                log["écarts de date archives vs BenchLM"].append(f"{p['model']}: archives {p['release']} / BenchLM {b['release']}")
            if p["open"] is None:
                p["open"] = b["open"]
        else:
            approx = b["release"].endswith("-01")  # BenchLM met le 1er du mois quand seul le mois est connu
            pool[k] = {
                "model": b["model"], "label": b["model"], "effort": None, "variant": None, "family": b["model"],
                "creator": b["creator"], "provider": b["creator"], "firstParty": True,
                "release": b["release"], "dateExact": not approx,
                "dateNote": "jour inconnu (BenchLM indique le 1er du mois)" if approx else None,
                "open": b["open"], "ctx": None, "era": ERA_ARCH, "sources": ["BenchLM"],
                "aa5": None, "benchlm": b["benchlm"], "mmlu": None, "gpqa": None, "gpqaSrc": None,
                "costTask": None, "timeTask": None, "ttft": None, "errRate": None,
                "priceIn": num(b["priceIn"]), "priceOut": num(b["priceOut"]),
                "priceNote": f"prix de liste (BenchLM, {bl_raw['pricingAsOf']})",
            }

    # ---------- 3. Doublons archives <-> AA
    by_key = collections.defaultdict(list)
    for r in recs:
        by_key[key(r["model"])].append(r)
        if key(r["model"], True) != key(r["model"]):
            by_key[key(r["model"], True)].append(r)
    drop = set()
    for k, p in list(pool.items()):
        twins = by_key.get(k)
        if not twins:
            continue
        if any(t["_hasEndpoint"] or t["aa5"] is not None for t in twins):
            # AA garde la ligne ; on y reporte les métriques d'archive
            for t in twins:
                t["mmlu"] = p["mmlu"]
                if p["gpqa"] is not None:
                    t.update(gpqa=p["gpqa"], gpqaSrc="éditeur")
                t["benchlm"] = t["benchlm"] if t["benchlm"] is not None else p["benchlm"]
                if t["priceOut"] is None and p["priceOut"] is not None:
                    t.update(priceIn=p["priceIn"], priceOut=p["priceOut"], priceNote=p["priceNote"])
                t["sources"] = sorted(set(t["sources"]) | set(p["sources"]))
                if p.get("refs"):
                    t["refs"] = p["refs"]
            log["archives fusionnées dans une ligne AA"].append(p["model"])
            del pool[k]
        else:
            # ligne AA sans endpoint ni score : l'archive garde la ligne et reprend ce qu'AA apporte
            for t in twins:
                if p["gpqa"] is None and t["gpqa"] is not None:
                    p.update(gpqa=t["gpqa"], gpqaSrc=t["gpqaSrc"])
                p["ctx"] = p["ctx"] or t["ctx"]
                if not p["release"]:
                    p.update(release=t["release"], dateExact=True)
                drop.add(id(t))
            p["sources"] = sorted(set(p["sources"]) | {"AA"})
            log["lignes AA sans endpoint absorbées par une archive"].append(p["model"])
    recs = [r for r in recs if id(r) not in drop] + list(pool.values())
    for r in recs:
        r.setdefault("_hasEndpoint", False)
        r["mmluSrc"] = "éditeur (recherche web)" if r["mmlu"] is not None else None
    ext_dates = ext_merge.apply(recs, log, ERA_ARCH)
    for r in recs:
        for f in ("arena", "arenaDate", "eci", "mmluSrc"):
            r.setdefault(f, None)
        if r["release"] and len(r["release"]) == 7:
            r["release"] += "-01"

    catalog.apply(recs, log)

    # ---------- 4. Valeurs confirmées par l'utilisateur, champs dérivés, identifiants
    for r in recs:
        v = VERIFIED.get(r["model"])
        if v:
            d, pin, pout = v
            if d and r["release"] != d:
                r["dateNote"] = f"disponibilité générale ; annonce le {r['release']} selon AA/BenchLM"
                log["dates remplacées par la valeur confirmée"].append(f"{r['model']}: {r['release']} -> {d}")
                r["release"] = d
            if d:
                r["dateExact"] = True
            if r["firstParty"] and not r["variant"] and (r["priceIn"], r["priceOut"]) != (pin, pout):
                if r["priceOut"] is None:
                    r.update(priceIn=pin, priceOut=pout, priceNote="prix de liste (confirmé)")
                else:
                    log["prix différent de la valeur confirmée"].append(f"{r['label']} @ {r['provider']}: {r['priceIn']}/{r['priceOut']} vs {pin}/{pout}")
        r["blended"] = blended(r["priceIn"], r["priceOut"])
        r.pop("_hasEndpoint", None)
    seen = collections.Counter()
    for r in recs:
        base = slugify(f"{r['label']}-{r['provider'] or 'sans-endpoint'}")
        seen[base] += 1
        r["id"] = base if seen[base] == 1 else f"{base}-{seen[base]}"
    recs.sort(key=lambda r: (r["era"], r["creator"], r["model"], r["provider"] or "", r["effort"] or ""))

    meta = {
        "built": datetime.date.today().isoformat(), "aaFetched": aa_raw["fetched"], "aaIndexVersion": aa_raw["indexVersion"],
        "benchlmFetched": bl_raw["fetched"], "benchlmPricingAsOf": bl_raw["pricingAsOf"],
        "counts": dict(collections.Counter(r["era"] for r in recs)), "ext": ext_dates,
    }
    recs = [{k: v for k, v in r.items() if v is not None and v != [] and not k.startswith("_")} for r in recs]
    (ROOT / "data.json").write_text(json.dumps({"meta": meta, "records": recs}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    recs = [collections.defaultdict(lambda: None, r) for r in recs]

    # ---------- Rapport
    print(f"data.json : {len(recs)} records", meta["counts"])
    print("par source :", dict(collections.Counter(s for r in recs for s in r["sources"])))
    print("fournisseurs :", len({r["provider"] for r in recs}), collections.Counter(r["provider"] for r in recs).most_common(40))
    fields = ["release", "open", "ctx", "aa5", "benchlm", "arena", "eci", "mmlu", "gpqa", "costTask", "timeTask", "ttft", "errRate", "priceIn", "priceOut", "blended", "aa43", "cost43", "hle", "mmluPro", "params", "speed", "h"]
    for era in (ERA_AA, ERA_ARCH, catalog.ERA):
        sub = [r for r in recs if r["era"] == era]
        print(f"\n{era} ({len(sub)}) — champs manquants :", {f: sum(r.get(f) is None for r in sub) for f in fields})
        print("  firstParty :", dict(collections.Counter(str(r["firstParty"]) for r in sub)),
              "| dates approx. :", sum(r["dateExact"] is False for r in sub))
    print("\ndates approximatives :", sum(r["dateExact"] is False for r in recs), dict(collections.Counter((r.get("dateNote") or "?")[:40] for r in recs if r["dateExact"] is False)))
    print("années :", sorted(collections.Counter((r["release"] or "?")[:4] for r in recs).items()))
    print("créateurs (archives) :", collections.Counter(r["creator"] for r in recs if r["era"] == ERA_ARCH).most_common(80))
    for k, v in log.items():
        v = sorted(set(v))
        print(f"\n{k} ({len(v)}) :", v[:8], "…" if len(v) > 25 else "")



if __name__ == "__main__":
    main()
