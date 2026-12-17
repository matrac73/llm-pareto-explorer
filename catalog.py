"""Branche l'historique (history/offers.jsonl, history/scores.jsonl) sur les records de data.json.

1. rapproche chaque offre fournisseur d'un modèle connu, ou crée le modèle ;
2. fusionne les sources d'une même offre (officielle > AA > models.dev > LiteLLM > OpenRouter) en une suite datée de prix ;
3. reporte sur chaque record les scores AA (index v4.3, GPQA, MMLU-Pro, HLE) et les métriques connues du modèle ;
4. remplace les dates approximatives par une date au jour près quand une source la donne ;
5. ajoute les modèles de langage d'Epoch AI (paramètres, dates depuis 2018).
"""
import collections, csv, datetime, io, re
import importlib.util
from common import ROOT, RAW
from ext_merge import Index, nkey, lab
from history import read

_s = importlib.util.spec_from_file_location("scrape_aa", ROOT / "01_scrape_aa.py")
_m = importlib.util.module_from_spec(_s)
_s.loader.exec_module(_m)
split_label = _m.split_label

ERA = "Catalogues fournisseurs"
RANK = {"Azure": 0, "AWS": 0, "AA": 1, "models.dev": 2, "OpenRouter": 2, "LiteLLM": 3, "OpenRouter-endpoints": 4}
NAMES = {"Azure": "Azure Retail Prices (officiel)", "AWS": "AWS Price List (officiel)", "AA": "Artificial Analysis", "models.dev": "models.dev", "LiteLLM": "LiteLLM",
         "OpenRouter": "OpenRouter", "OpenRouter-endpoints": "OpenRouter (hébergeurs)"}
# labo -> sa propre plateforme (nom de fournisseur)
HOUSE = {"Alibaba": "Alibaba Cloud", "Z AI": "Zai", "Amazon": "Amazon Bedrock", "Microsoft": "Microsoft Azure", "ByteDance": "BytePlus (ByteDance)", "Sapiens AI": "Agnes AI"}
CN = {"Alibaba Cloud (Chine)": "Alibaba", "Zai (Chine)": "Z AI", "Kimi (Chine)": "Kimi", "MiniMax (Chine)": "MiniMax", "StepFun (Chine)": "StepFun", "Volcengine (ByteDance)": "ByteDance"}

GUESS = [(r"euryale|lumimaid|stheno|lunaris|dobby|^eva|hanami|shisa|wayfarer|tiefighter|phind|reflection-|tool-use|soliloquy|electra|solidity|heretic|uncensored|mythomax|weaver|airoboros|rocinante|unslop|cydonia|skyfall|anubis|magnum|nous-capybara|toppy|remm|midnight|synthia|noromaid|psyfighter|goliath|celeste|starcannon|chronos|mytho|bagel|fimbulvetr|openhermes|lzlv|sorcerer|inflatebot|behemoth|valkyrie|deephermes-abl", "Communauté"),
         (r"sonar|pplx|r1-1776", "Perplexity"), (r"cogito", "Deep Cogito"), (r"typhoon", "Typhoon"), (r"^snowflake", "Snowflake"), (r"palmyra", "Writer"), (r"^(gpt|chatgpt|o[134]\b|o[134]-|davinci|babbage|curie|ada\b|text-(davinci|curie|ada|babbage)|codex|code-(davinci|cushman)|daybreak)", "OpenAI"), (r"claude", "Anthropic"), (r"gemini|gemma|palm|bison|unicorn|learnlm|medlm", "Google"),
         (r"nemotron|minitron|nvidia", "NVIDIA"), (r"hermes|deephermes", "Nous Research"), (r"dolphin", "Cognitive Computations"), (r"deepseek", "DeepSeek"),
         (r"llama|muse|^l3", "Meta"), (r"mi[sx]tral|codestral|devstral|magistral|pixtral|ministral|leanstral", "Mistral"), (r"qwen|qwq|qvq|tongyi", "Alibaba"), (r"grok", "xAI"), (r"^glm|chatglm|^z1", "Z AI"),
         (r"kimi|moonshot", "Kimi"), (r"minimax|abab", "MiniMax"), (r"command|aya|^c4ai|north-mini", "Cohere"), (r"jamba|jurassic|^j2", "AI21 Labs"), (r"^(amazon[ .-])?(nova|titan)|^amazon", "Amazon"), (r"^phi|wizardlm|^mai[\s-]|^orca", "Microsoft"),
         (r"sonar|pplx|r1-1776", "Perplexity"), (r"granite", "IBM"), (r"mercury", "Inception"), (r"palmyra", "Writer"), (r"olmo|tulu|molmo", "Allen AI"), (r"^yi\b|^yi-", "01.AI"), (r"^step", "StepFun"), (r"mimo", "Xiaomi"), (r"hunyuan|^hy\d", "Tencent"),
         (r"ernie", "Baidu"), (r"doubao|^seed|^bytedance", "ByteDance"), (r"^ling|^ring", "InclusionAI"), (r"^lfm", "Liquid AI"), (r"solar", "Upstage"), (r"exaone", "LG"), (r"inkling", "Thinking Machines"), (r"falcon", "TII"), (r"dbrx|dolly", "Databricks"), (r"^mpt", "MosaicML"),
         (r"arctic", "Snowflake"), (r"reka", "Reka AI"), (r"trinity|^arcee|virtuoso|maestro|caller", "Arcee AI"), (r"internlm|intern-s", "Shanghai AI Laboratory"), (r"longcat", "Meituan"), (r"^kat", "Kwaipilot"), (r"sarvam", "Sarvam AI"), (r"^fugu|sakana", "Sakana AI"), (r"cogito", "Deep Cogito"),
         (r"gigachat", "Sber"), (r"^intellect", "Prime Intellect"), (r"apertus", "Swiss AI"), (r"vicuna", "LMSYS"), (r"baichuan", "Baichuan"), (r"laguna|malibu", "Poolside"), (r"morph", "Morph"), (r"zephyr|smollm", "Hugging Face"), (r"openchat", "OpenChat"), (r"^minicpm", "OpenBMB"), (r"sensenova", "SenseTime"), (r"swallow", "Tokyo Tech"), (r"stable-?lm", "Stability AI")]


def guess(name):
    s = re.sub(r"^.*/", "", name.lower()).strip()
    return next((v for rx, v in GUESS if re.search(rx, s)), None)


REGION = re.compile(r"\((US|EU|AU|JP|India|Canada|APAC|UK|GovCloud|Europe|Japan|Australia)\)")
SPEED = r"[\s\-(]*\b(ultra ?fast|fast|turbo|ultra|high throughput|latency optimized|tee|spot|dynamic|specdec|lite)\)?$"
VENDOR = r"^(anthropic|meta|amazon|mistral|cohere|ai21|deepseek|openai|qwen|google|nvidia|moonshotai|moonshot|minimax|zai|writer|xai|databricks|fw|azure|nim|hf|zai-org|bedrock)[.\-_]+(?=[a-z])"


def clean_id(s):
    s = re.sub(r"^system\.ai\.", "", re.sub(r"^.*/", "", s.lower()))
    s = re.sub(r":.*$", "", re.sub(r"@.*$", "", s))
    keep = s
    s = re.sub(VENDOR, "", s)
    if not re.search(r"[a-z]{2}.*\d|[a-z]{4}", s):          # « deepseek-v3 » -> ne pas réduire à « v3 »
        s = keep
    if re.match(r"^(large|small|medium|r1|v\d|coder|chat|reasoner|nemo|7b|8x7b)", s):
        s = keep
    s = re.sub(r"-v\d+$", "", s) if re.match(r"^(claude|nova|titan|llama\d?|command|jamba|mi[sx]tral|gpt-oss|qwen)", s) and re.search(r"-v[12]$", s) and not re.search(r"deepseek", s) else s
    s = re.sub(r"(\d)p(\d)", r"\1.\2", s)
    s = re.sub(r"[-_](maas|tee|fp\d+|int[48]|bf16|awq|gptq|hf|quantized|nvfp4|w8a8|together|lite-tee|\d+-?bit)\b", "", s)
    s = re.sub(r"^meta-llama-", "llama-", s)
    if s.startswith("llama"):
        s = re.sub(r"-turbo$|-(17b|109b|400b)?-?(16e|128e)(?=-|$)", "", s)
        s = re.sub(r"^llama-?(\d)-(\d)-", r"llama-\1.\2-", s)
    return s.strip("-_ ")


def days(a, b):
    f = lambda s: datetime.date.fromisoformat(s if len(s) > 7 else s + "-01")
    return abs((f(a) - f(b)).days)


def apply(recs, log):
    from importlib import import_module
    # prix symboliques (moins de 0,003 $ le million de tokens en sortie) : tarif de façade, pas une offre comparable
    offers = [o for o in read("offers") if o["p"] and o["p"][-1][2] >= 0.003]
    alive = collections.defaultdict(str)
    for o in offers:
        alive[o["src"]] = max(alive[o["src"]], o["last"])
    for r in recs:                                            # une même plateforme = un seul nom
        if r["era"] != "Leaderboard AA" and r["provider"] == r["creator"]:
            r["provider"], r["_prov0"] = HOUSE.get(r["creator"], r["provider"]), r["provider"]
        if r["provider"] == "SpaceXAI":
            r["provider"] = "xAI"
    idx = Index(recs)
    ident_of = lambda r: r["creator"] + "|" + r["model"]
    by_ident = collections.defaultdict(list)
    for r in recs:
        by_ident[ident_of(r)].append(r)

    # ---------- 1. offre -> modèle
    newm, buckets, unknown = {}, collections.defaultdict(list), collections.Counter()
    order = {"AA": 0, "Azure": 1, "AWS": 1, "models.dev": 2, "OpenRouter": 3, "OpenRouter-endpoints": 4, "LiteLLM": 5}
    for o in sorted(offers, key=lambda o: order[o["src"]]):
        name = o.get("name") or ""
        eff = var = None
        if o["src"] == "AA":
            name, eff, var = split_label(name)
        if REGION.search(name) or re.match(r"^(au|in|eu|us|jp|ca|apac)\b[ .]+(anthropic|amazon)", (name + "|" + o["id"]).lower()) or re.match(r"^(in|eu|us|jp|au|ca|apac|us-gov)\.", o["id"]):
            continue                                          # déclinaison régionale d'une offre déjà suivie
        if re.search(r"latest", o["id"], re.I) and not re.search(r"chatgpt-4o-latest|codex-mini-latest", o["id"]):
            continue                                          # alias mouvant : ce n'est pas un modèle
        name = re.sub(r"\s*\(Global\)$|\s+private$|\s+East US 2.*$", "", name).strip()
        if o["src"] != "AA":
            name, _, v2 = split_label(name)
            if v2 and re.search(r"\d", v2):                   # « GPT-4o (2024-11-20) » : la date fait partie du nom
                name = f"{name} ({v2})"
        cid = clean_id(o["id"]) if o["src"] not in ("AA", "Azure", "AWS") else name
        rs = idx.find([name, cid], o.get("rel"))
        if not rs and not re.search(r"grok|gpt-[34]", name + cid, re.I):
            base = [re.sub(SPEED, "", x, flags=re.I) for x in (name, cid)]
            if base != [name, cid]:
                rs = idx.find(base, o.get("rel"))
                var = var or ("Fast" if rs else None)
        if rs:
            ident = ident_of(rs[0])
        else:
            k = nkey(cid) or nkey(name)
            if k not in newm:
                cr = guess(cid) or guess(name)
                if not cr:
                    unknown[name or cid] += 1
                    continue
                newm[k] = {"creator": cr, "model": re.sub(r"\s*\((latest|free|beta)\)$", "", name, flags=re.I) or cid, "key": k}
                nm = newm[k]
                stub = {"model": nm["model"], "label": nm["model"], "creator": cr, "release": o.get("rel"), "_new": nm}
                idx.add(stub)
                nm["stub"] = stub
            ident = newm[k]["creator"] + "|" + newm[k]["model"]
            newm[k].setdefault("ids", set()).add(ident)
        o.update(_ident=ident, _eff=eff, _var=var)
        buckets[(o["prov"], ident)].append(o)

    # ---------- 2. dates de sortie au jour près, licence, contexte, par modèle
    info = collections.defaultdict(lambda: {"rel": [], "open": [], "ctx": []})
    for (pv, ident), os_ in buckets.items():
        house = HOUSE.get(ident.split("|")[0], ident.split("|")[0]) == pv
        for o in os_:
            i = info[ident]
            if o.get("rel") and len(o["rel"]) == 10:
                i["rel"].append((0 if o["src"] == "AA" else 1 if house else 2, o["rel"], "AA" if o["src"] == "AA" else "models.dev"))
            if o.get("open") is not None and o["src"] != "OpenRouter-endpoints":
                i["open"].append((0 if house else 1, o["open"]))
            if o.get("ctx"):
                i["ctx"].append((0 if house else 1, int(o["ctx"])))
    fixed = 0
    for r in recs:
        i = info.get(ident_of(r))
        if not i:
            continue
        if r["dateExact"] is False and i["rel"]:
            _, d, src = min(i["rel"])
            if days(d, r["release"]) <= 200 and not (src == "models.dev" and d.endswith("-01")):
                r.update(release=d, dateExact=True, dateNote=f"date de sortie selon {src}")
                fixed += 1
        if r["open"] is None and i["open"]:
            r["open"] = min(i["open"])[1]
        if r["ctx"] is None and i["ctx"]:
            r["ctx"] = min(i["ctx"])[1]
    log["dates approximatives remplacées par une date au jour près (AA / models.dev)"].append(str(fixed))

    # ---------- 3. fusion des sources d'une offre, création des records
    made, attached = 0, 0
    for (pv, ident), os_ in buckets.items():
        creator, model = ident.split("|", 1)
        os_.sort(key=lambda o: (RANK[o["src"]], -len(o["p"])))
        std = [o for o in os_ if not o.get("_var")]
        if not std:                                           # seule une variante rapide existe chez ce fournisseur
            if not any(o["src"] != "AA" for o in os_):
                std = os_
            else:
                continue
        h = [list(p) for p in std[0]["p"]]
        for o in std[1:]:
            h = [list(p) for p in o["p"] if p[0] < h[0][0]] + h
        hh = []
        for p in sorted(h):
            if not hh or hh[-1][1:] != p[1:]:
                hh.append(p)
        last = max(o["last"] for o in os_)
        off = None if any(days(o["last"], alive[o["src"]]) <= 21 for o in os_) else last
        srcs = sorted({NAMES[o["src"]] for o in os_})
        mine = [r for r in by_ident.get(ident, []) if r["provider"] == pv]
        if mine:
            for r in mine:
                attached += 1
                if r["era"] == "Leaderboard AA":
                    r["h"] = hh if r["variant"] is None and abs(hh[-1][2] - (r["priceOut"] or 0)) < 1e-6 else None
                elif r["priceOut"] is not None:              # prix de lancement connu : il ouvre l'historique
                    L = [r["release"], r["priceIn"], r["priceOut"]]
                    r["h"] = [L] + [p for p in hh if p[0] > r["release"]]
                    r["h"] = [p for n, p in enumerate(r["h"]) if n == 0 or p[1:] != r["h"][n - 1][1:]]
                    r["off"] = off
                else:
                    r.update(priceIn=hh[0][1], priceOut=hh[0][2], priceNote=f"premier prix relevé le {hh[0][0]} ({', '.join(srcs)})", h=hh, off=off)
                r["psrc"] = srcs
            continue
        sib = by_ident.get(ident, [])
        i = info[ident]
        rel = next((r["release"] for r in sib if r["release"] and r["dateExact"]), None)
        exact, note = True, None
        if not rel and i["rel"]:
            _, rel, s = min(i["rel"])
            exact, note = not (s == "models.dev" and rel.endswith("-01")), f"date de sortie selon {s}"
        if not rel and sib:
            rel, exact, note = sib[0]["release"], sib[0]["dateExact"], sib[0]["dateNote"]
        if not rel:
            rel, exact, note = min(o.get("added") or o["first"] for x, v in buckets.items() if x[1] == ident for o in v), False, "première apparition dans un catalogue de prix (la sortie peut être antérieure)"
        op = next((r["open"] for r in sib if r["open"] is not None), None)
        if op is None and i["open"]:
            op = min(i["open"])[1]
        fp = HOUSE.get(creator, creator) == pv or CN.get(pv) == creator
        effs = {}
        for o in os_:
            if o["src"] == "AA" and not o.get("_var"):
                effs.setdefault(o["_eff"], o)
        for eff, a in (effs or {None: {}}).items():
            r = {"model": model, "label": model + (f" ({eff})" if eff else ""), "effort": eff, "variant": None, "family": sib[0]["family"] if sib else model, "creator": creator, "provider": pv, "firstParty": fp,
                 "release": rel, "dateExact": exact, "dateNote": note, "open": op, "ctx": next((int(o["ctx"]) for o in os_ if o.get("ctx")), None) or (min(i["ctx"])[1] if i["ctx"] else None), "era": ERA, "sources": ["Catalogue"],
                 "aa5": None, "benchlm": None, "mmlu": None, "gpqa": None, "gpqaSrc": None, "costTask": None, "timeTask": None, "ttft": a.get("ttft"), "speed": a.get("speed"), "perfDate": a.get("perfDate"), "errRate": None,
                 "priceIn": hh[-1][1], "priceOut": hh[-1][2], "priceNote": f"{'dernier prix avant retrait' if off else 'prix relevé'} le {last} ({', '.join(srcs)})", "h": hh, "off": off, "psrc": srcs, "_hasEndpoint": True}
            recs.append(r)
            by_ident[ident].append(r)
            made += 1
    log["offres de catalogues"].append(f"{made} records créés, {attached} records existants enrichis, {len(newm)} modèles nouveaux ; {len(unknown)} modèles ignorés faute de labo identifiable")
    log["modèles ignorés (labo inconnu)"] += [k for k, _ in unknown.most_common(40)]

    for r in recs:                                            # modèle de recherche jamais vendu : pas de plateforme
        if r.get("_prov0") and r["priceOut"] is None:
            r["provider"] = r["_prov0"]

    # ---------- 4. scores : AA historique (par niveau d'effort), puis report entre records d'un même modèle
    table = collections.defaultdict(list)
    for s in read("scores"):
        m, eff, var = split_label(s["name"])
        dates = [v for v in re.findall(r"\(([^()]*)\)", s["name"]) if re.search(r"'\d\d", v)]
        e = {"eff": eff, "rel": s.get("rel"), "lab": lab(s.get("lab")), "n": s["name"]}
        for k in ("gpqa", "hle", "mmluPro", "mmlu"):
            if s["m"].get(k):
                e[k] = s["m"][k][-1][1]
        for p in s["m"].get("aa", []):
            if p[2] == "v4.3":
                e["aa43"], e["aa43Est"] = p[1], p[3]
        for p in s["m"].get("cost", []):
            if p[2] == "v4.3":
                e["cost43"] = p[1]
        for k in {nkey(m), nkey(s["name"])} | ({nkey(m, True)} if dates or s.get("rel") else set()):
            table[k].append(e)
    nsc = 0
    for r in recs:
        c = None
        for k in (nkey(r["label"]), nkey(r["model"]), nkey(r["model"], True)):
            c = table.get(k)
            if c:
                c = [e for e in c if not (e["rel"] and r["release"] and days(e["rel"], r["release"]) > 45)] or None
            if c:
                break
        if not c:
            continue
        same = [e for e in c if e["eff"] == r["effort"]]
        c = same or c                                         # effort inconnu : meilleure configuration mesurée
        for k in ("aa43", "hle", "mmluPro", "cost43", "gpqa", "mmlu"):
            have = [e for e in c if e.get(k) is not None]
            if not have or r.get(k) is not None:
                continue
            e = max(have, key=lambda e: e[k]) if k != "cost43" else max(have, key=lambda e: e.get("aa43") or 0)
            r[k] = round(e[k], 4 if k == "cost43" else 2)
            if k == "gpqa":
                r["gpqaSrc"] = "AA (mesuré, archives)"
            if k == "mmlu":
                r["mmluSrc"] = "AA (mesuré ou repris, 2024-2025)"
            if k == "aa43":
                r["aa43Est"] = e["aa43Est"]
                nsc += 1
        if "AA" not in r["sources"]:
            r["sources"] = r["sources"] + ["AA"]
    for rs in by_ident.values():
        for k, extra in (("benchlm", ()), ("arena", ("arenaDate",)), ("eci", ()), ("gpqa", ("gpqaSrc",)), ("mmlu", ("mmluSrc",)), ("hle", ()), ("mmluPro", ()), ("params", ())):
            src = next((r for r in rs if r.get(k) is not None), None)
            if src:
                for r in rs:
                    if r.get(k) is None:
                        r[k] = src[k]
                        for x in extra:
                            r[x] = src.get(x)
    log["index AA v4.3 rattaché"].append(f"{nsc} records")

    # ---------- 5. Epoch AI, tous modèles de langage : dates, paramètres
    p = next(iter(RAW.glob("ext/*all_ai_models*.csv")), None)
    ne = nd = 0
    if p:
        idx = Index(recs)
        for e in csv.DictReader(io.StringIO(p.read_text(encoding="utf-8", errors="replace"))):
            d = e.get("Publication date") or ""
            if "Language" not in (e.get("Domain") or "") or d < "2018" or len(d) != 10:
                continue
            try:
                params = float(e.get("Parameters") or "nan") / 1e9
            except ValueError:
                params = float("nan")
            params = None if params != params else round(params, 3)
            rs = idx.find([e["Model"]], d)
            acc = e.get("Model accessibility") or ""
            op = True if acc.startswith("Open weights") else False if acc else None
            if rs:
                for r in rs:
                    if r.get("params") is None:
                        r["params"] = params
                    if r["open"] is None:
                        r["open"] = op
                    if r["dateExact"] is False and days(d, r["release"]) <= 200:
                        r.update(release=d, dateExact=True, dateNote="date de publication selon Epoch AI")
                        nd += 1
            elif params:
                r = {"model": e["Model"], "label": e["Model"], "effort": None, "variant": None, "family": e["Model"], "creator": lab(e.get("Organization")) or "Inconnu", "provider": None, "firstParty": None, "release": d, "dateExact": True, "dateNote": "date de publication selon Epoch AI",
                     "open": op, "ctx": None, "era": "Archives historiques", "sources": ["Epoch"], "aa5": None, "benchlm": None, "mmlu": None, "gpqa": None, "gpqaSrc": None, "costTask": None, "timeTask": None, "ttft": None, "errRate": None, "priceIn": None, "priceOut": None, "priceNote": None, "params": params,
                     "refs": {"publication": e["Link"]} if (e.get("Link") or "").startswith("http") else None}
                recs.append(r)
                idx.add(r)
                ne += 1
    log["Epoch AI, catalogue complet"].append(f"{ne} modèles de langage ajoutés (paramètres + date), {nd} dates précisées")
    return recs
