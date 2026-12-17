"""Enrichit les records avec les jeux de données historiques (06_scrape_perf_ext.py, 07_scrape_price_ext.py).

Règles : on ne remplace jamais une valeur déjà présente (les archives « éditeur » et AA priment) ; chaque valeur ajoutée
garde sa provenance (mmluSrc, gpqaSrc, priceNote, dateNote) ; un modèle inconnu des autres sources devient un record
d'archive seulement s'il apporte au moins une métrique ou un prix daté.
"""
import collections, datetime, json, re
from common import RAW
from history import keep_rows

LABS = {
    "gemini": "Google", "vertex_ai-language-models": "Google", "cohere_chat": "Cohere", "dashscope": "Alibaba", "moonshot-ai": "Kimi",
    "openai": "OpenAI", "google": "Google", "google deepmind": "Google", "deepmind": "Google", "google research": "Google",
    "anthropic": "Anthropic", "meta": "Meta", "meta ai": "Meta", "meta-llama": "Meta", "mistral": "Mistral", "mistral ai": "Mistral",
    "mistralai": "Mistral", "alibaba": "Alibaba", "qwen": "Alibaba", "deepseek": "DeepSeek", "deepseek-ai": "DeepSeek",
    "xai": "xAI", "x-ai": "xAI", "zai": "Z AI", "z-ai": "Z AI", "z.ai": "Z AI", "z.ai (zhipu ai)": "Z AI", "zhipu ai (tsinghua)": "Z AI",
    "zhipu ai": "Z AI", "thudm": "Z AI", "moonshot": "Kimi", "moonshot ai": "Kimi", "moonshotai": "Kimi", "nvidia": "NVIDIA",
    "microsoft": "Microsoft", "microsoft research": "Microsoft", "microsoft-ai": "Microsoft", "amazon": "Amazon", "cohere": "Cohere",
    "ai21": "AI21 Labs", "ai21 labs": "AI21 Labs", "ai21-labs": "AI21 Labs", "tencent": "Tencent", "baidu": "Baidu",
    "bytedance": "ByteDance", "bytedance-seed": "ByteDance", "minimax": "MiniMax", "ibm": "IBM", "ibm-granite": "IBM",
    "01.ai": "01.AI", "01-ai": "01.AI", "zeroone-ai": "01.AI", "tii": "TII", "technology innovation institute": "TII",
    "allenai": "Allen AI", "allen ai": "Allen AI", "allen institute for ai": "Allen AI", "thinky": "Thinking Machines",
    "thinking machines": "Thinking Machines", "thinkingmachines": "Thinking Machines", "liquid": "Liquid AI", "liquid ai": "Liquid AI",
    "stepfun": "StepFun", "xiaomi": "Xiaomi", "reka-ai": "Reka AI", "reka ai": "Reka AI", "rekaai": "Reka AI",
    "inception": "Inception", "inception-ai": "Inception", "upstage": "Upstage", "upstage ai": "Upstage", "perplexity": "Perplexity",
    "perplexity ai": "Perplexity", "nousresearch": "Nous Research", "nous research": "Nous Research", "arcee-ai": "Arcee AI",
    "arcee ai": "Arcee AI", "inclusionai": "InclusionAI", "inclusion ai": "InclusionAI", "databricks": "Databricks",
    "mosaicml": "MosaicML", "lmsys": "LMSYS", "huggingface": "Hugging Face", "hugging face": "Hugging Face", "stability-ai": "Stability AI",
    "stability ai": "Stability AI", "snowflake": "Snowflake", "inflection": "Inflection AI", "inflection ai": "Inflection AI",
    "baichuan": "Baichuan", "salesforce": "Salesforce", "eleutherai": "EleutherAI", "together": "Together", "lg": "LG",
    "huawei": "Huawei", "apple": "Apple", "meituan": "Meituan", "kwaipilot": "Kwaipilot", "sakana": "Sakana AI",
    "cerebras systems": "Cerebras", "lg ai research": "LG", "baichuan ai": "Baichuan", "inception labs": "Inception",
    "nexusflow": "NexusFlow", "tsinghua": "Tsinghua", "uc-berkeley": "UC Berkeley", "openbmb": "OpenBMB", "upstage ai": "Upstage",
    "shanghai ai laboratory/sensetime": "Shanghai AI Laboratory", "sarvam.ai": "Sarvam AI", "stanford": "Stanford", "uw": "UW", "aion-labs": "AionLabs", "deepcogito": "Deep Cogito", "poolside": "Poolside", "writer": "Writer",
}
# Créateurs OpenRouter retenus pour créer un record (labos ; pas les fine-tunes communautaires)
OR_LABS = {"openai", "qwen", "google", "anthropic", "mistralai", "deepseek", "perplexity", "meta-llama", "x-ai", "z-ai", "nvidia",
           "inclusionai", "arcee-ai", "microsoft", "moonshotai", "allenai", "cohere", "minimax", "meta", "liquid", "tencent", "xiaomi",
           "aion-labs", "ai21", "baidu", "inception", "amazon", "bytedance-seed", "deepcogito", "upstage", "01-ai", "kwaipilot",
           "stepfun", "thudm", "sakana", "thinkingmachines", "ibm-granite", "poolside", "bytedance", "inflection", "meituan",
           "rekaai", "alibaba", "databricks", "nousresearch", "writer"}

_DATE = re.compile(r"\b(20\d{6}|20\d\d-\d\d-\d\d|20\d\d-\d\d|\d{2}-\d{2}|\d{4})\b")
_MONTH = re.compile(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec|january|february|march|april|june|july|august|september|october|november|december)\b\.?\s*(20\d\d|'\d\d)?")


PREFIX = [("claude", "Anthropic"), ("qwen", "Alibaba"), ("codeqwen", "Alibaba"), ("deepseek", "DeepSeek"), ("palm", "Google"),
          ("yi-", "01.AI"), ("c4ai-command", "Cohere"), ("chatglm", "Z AI"), ("granite", "IBM"), ("internlm", "Shanghai AI Laboratory"),
          ("gpt-", "OpenAI"), ("gemini", "Google"), ("llama", "Meta"), ("mistral", "Mistral")]


def lab(name, model=None):
    if not name and model:
        m = model.lower()
        return next((v for p, v in PREFIX if m.startswith(p)), None)
    if not name:
        return None
    first = re.split(r"[,/]", name)[0].strip()
    return LABS.get(name.strip().lower()) or LABS.get(first.lower()) or first


# Instantanés datés écrits différemment selon les sources
SAME = {"gpt4o0513": "gpt4o", "gpt4o20240513": "gpt4o", "gpt4omay24": "gpt4o", "gpt4omay2024": "gpt4o",
        "gpt4o0806": "gpt4o20240806", "gpt4oaug24": "gpt4o20240806", "gpt4oaug2024": "gpt4o20240806",
        "gpt4o1120": "gpt4o20241120", "gpt4onov24": "gpt4o20241120", "gpt4onov2024": "gpt4o20241120",
        "gpt4omini0718": "gpt4omini", "gpt4omini20240718": "gpt4omini", "o11217": "o1", "o120241217": "o1", "o1preview20240912": "o1preview", "o1mini20240912": "o1mini",
        "o30416": "o3", "o320250416": "o3", "o3mini0131": "o3mini", "o3mini20250131": "o3mini", "o4mini0416": "o4mini", "o4mini20250416": "o4mini",
        "gpt350turbo0301": "gpt35turbo", "gpt35turbo0301": "gpt35turbo", "gpt35turbojan2024": "gpt35turbo0125", "gpt35turbonov2023": "gpt35turbo1106", "gpt35turbojun2023": "gpt35turbo0613",
        "gpt35turbo16k0613": "gpt35turbo16k", "gpt35turbo16k0125": "gpt35turbo0125", "gpt35turbo16k1106": "gpt35turbo1106", "gpt40314": "gpt4", "gpt432k0314": "gpt432k", "gpt432k0613": "gpt432k",
        "gpt4turbonov2023": "gpt4turbo", "gpt41106preview": "gpt4turbo", "gpt4turbopreview1106": "gpt4turbo", "gpt40125preview": "gpt4turbo0125preview", "gpt4turbopreview": "gpt4turbo0125preview", "gpt4turbopreview0125": "gpt4turbo0125preview",
        "gpt4turboapr2024": "gpt4turbo20240409", "gpt450227": "gpt45", "gpt45preview": "gpt45", "gpt45preview20250227": "gpt45",
        "claude35sonnetjune2024": "claudesonnet35", "claudesonnet35june2024": "claudesonnet35", "claudesonnet35june24": "claudesonnet35", "claudesonnet3520240620": "claudesonnet35",
        "claudesonnet35oct24": "claudesonnet35v2", "claudesonnet35oct2024": "claudesonnet35v2", "claudesonnet3520241022": "claudesonnet35v2", "claudesonnet35new": "claudesonnet35v2", "claudesonnet35october2024": "claudesonnet35v2",
        "claudev1": "claude1claudev113", "claude1": "claude1claudev113", "claudeinstantv1": "claudeinstant1", "claudeinstant": "claudeinstant1", "claude20": "claude2",
        "deepseekv3mar2025": "deepseekv30324", "deepseekv3mar25": "deepseekv30324", "deepseekv3dec24": "deepseekv3", "deepseekr1may2025": "deepseekr10528", "deepseekr1jan25": "deepseekr1", "deepseekr10528may25": "deepseekr10528", "deepseekr10120": "deepseekr1", "deepseekreasoner": "deepseekreasoner"}


def nkey(name, loose=False):
    s = name.lower().strip()
    s = re.sub(r"^[^/\s]+/", "", s)                 # préfixe « org/ »
    s = re.sub(r"^[a-z0-9 .\-]+:\s+", "", s)        # préfixe « Org: »
    s = s.replace("(new)", "new")
    if loose:
        s = _MONTH.sub(" ", s)
        s = re.sub(r"\b(20\d{6}|20\d\d-\d\d-\d\d|20\d\d-\d\d)\b", " ", s)
        s = re.sub(r"(?<=[\s\-(])(0[1-9]|1[0-2])[\-]?([0-3]\d)(?=[\s)\-]|$)", " ", s)   # -0613, (12-10)
        s = re.sub(r"\b(preview|experimental|exp|latest)\b", " ", s)
    s = re.sub(r"\b(instruct|chat|it|hf)\b", " ", s)
    s = re.sub(r"[^a-z0-9]+", "", s)
    s = re.sub(r"^claude(\d+)(opus|sonnet|haiku|instant|fable|mythos)", r"claude\2\1", s)    # « Claude 4 Sonnet » = « Claude Sonnet 4 »
    s = re.sub(r"^metallama", "llama", s)
    s = re.sub(r"^llamav(\d)", r"llama\1", s)
    s = re.sub(r"^(llama4(?:maverick|scout))17b(16e|128e)?", r"\1", s)
    s = re.sub(r"^(llama[\d]+b)(8192|versatile|instant|standard|basic)$", r"\1", s)
    s = re.sub(r"^(phi3(?:mini|small|medium))(4k|8k|128k)$", r"\1", s)
    return SAME.get(s, s)


def _d(s):
    return datetime.date.fromisoformat(s if len(s) > 7 else s + "-01")


class Index:
    def __init__(self, recs):
        self.exact, self.loose = collections.defaultdict(list), collections.defaultdict(dict)
        for r in recs:
            self.add(r)

    def add(self, r):
        names = {r["model"], r["label"]}
        for n in names:
            k = nkey(n)
            if r not in self.exact[k]:
                self.exact[k].append(r)
            self.loose[nkey(n, True)].setdefault(r["creator"] + "|" + r["model"], []).append(r)

    def find(self, names, date=None):
        names = [n for n in names if n]
        for n in names:
            hit = self.exact.get(nkey(n))
            if hit:
                return hit
        for n in names:
            groups = self.loose.get(nkey(n, True))
            if groups and len(groups) == 1:          # repli « sans date ni preview » seulement s'il est sans ambiguïté
                return next(iter(groups.values()))
            if groups and date:                      # plusieurs instantanés : celui sorti à la même date (± 3 jours)
                near = [g for g in groups.values() if g[0]["release"] and abs((_d(g[0]["release"]) - _d(date)).days) <= 3]
                if len(near) == 1:
                    return near[0]
        return None


def load(name):
    """Lignes du dernier relevé + toutes celles déjà connues (history/rows_*.jsonl) : rien ne se perd."""
    p = RAW / f"ext_{name}.json"
    d = json.load(open(p, encoding="utf-8")) if p.exists() else {"rows": [], "fetched": None}
    key = (lambda r: f"{r.get('vendor') or r.get('provider') or ''}|{r['id']}") if name in ("llmprices", "prices_other", "litellm", "openrouter") else (lambda r: r["name"])
    heavy = ("gpqa_diamond_runs", "mmlu_entries", "variants", "priceHistory", "priceChanges", "training_dataset", "notes", "link_raw")
    rows = [{k: v for k, v in r.items() if k not in heavy} for r in d["rows"]]
    d["rows"] = keep_rows(name, rows, key, d.get("fetched") or "2026-12-16")
    return d


def apply(recs, log, era_arch):
    idx = Index(recs)
    made = collections.Counter()

    def new(model, creator, release, exact, note, src, open_=None):
        r = {"model": model, "label": model, "effort": None, "variant": None, "family": model, "creator": creator or "Inconnu",
             "provider": creator or "Inconnu", "firstParty": True, "release": release, "dateExact": exact, "dateNote": note,
             "open": open_, "ctx": None, "era": era_arch, "sources": [src], "aa5": None, "benchlm": None, "mmlu": None, "gpqa": None,
             "gpqaSrc": None, "costTask": None, "timeTask": None, "ttft": None, "errRate": None, "priceIn": None, "priceOut": None,
             "priceNote": None, "_hasEndpoint": False}
        recs.append(r)
        idx.add(r)
        made[src] += 1
        return [r]

    def tag(rs, src):
        for r in rs:
            if src not in r["sources"]:
                r["sources"] = r["sources"] + [src]

    def setm(rs, field, v, srcfield=None, src=None, nd=1):
        n = 0
        for r in rs:
            if v is not None and r.get(field) is None:
                r[field] = round(float(v), nd)
                if srcfield:
                    r[srcfield] = src
                n += 1
        return n

    # ---------- Epoch AI : dates de sortie, GPQA Diamond (runs Epoch), MMLU (papiers / HELM), indice ECI
    ep = load("epoch")
    for e in ep["rows"]:
        if not e.get("release_date") and not (e.get("gpqa_diamond") or e.get("mmlu") or e.get("eci")):
            continue
        rs = idx.find([e["name"]], e.get("release_date"))
        acc = e.get("accessibility") or ""
        op = True if acc.startswith("Open weights") else False if acc in ("API access", "Hosted access (no API)", "Unreleased") else None
        if not rs:
            if not e.get("release_date") or not (e.get("gpqa_diamond") or e.get("mmlu") or e.get("eci")):
                continue
            rs = new(e["name"], lab(e.get("organisation"), e["name"]), e["release_date"], True, None, "Epoch", op)
        else:
            tag(rs, "Epoch")
        setm(rs, "gpqa", e.get("gpqa_diamond"), "gpqaSrc", f"Epoch AI (mesuré, {e.get('gpqa_diamond_model_version') or 'run Epoch'})")
        shots = e.get("mmlu_shots")
        setm(rs, "mmlu", e.get("mmlu"), "mmluSrc", f"Epoch AI — {e.get('mmlu_source') or 'source citée par Epoch'}" + (f", {shots}-shot" if shots is not None else ""))
        setm(rs, "eci", e.get("eci"), nd=1)
        for r in rs:
            if r["open"] is None:
                r["open"] = op

    # ---------- LifeArchitect « Models Table » : MMLU / GPQA annoncés par les labos, mois d'annonce
    la = load("lifearchitect")
    for e in la["rows"]:
        if not (e.get("mmlu") or e.get("gpqa")):
            continue
        rs = idx.find([e["name"]])
        if not rs:
            if not e.get("announced"):
                continue
            rs = new(e["name"], lab(e.get("lab")), e["announced"] + "-01", False, "mois d'annonce (LifeArchitect), jour inconnu", "LifeArchitect")
            if e.get("paper"):
                rs[0]["refs"] = {"annonce": e["paper"]}
        else:
            tag(rs, "LifeArchitect")
        setm(rs, "mmlu", e.get("mmlu"), "mmluSrc", "LifeArchitect (valeur annoncée par le labo)")
        setm(rs, "gpqa", e.get("gpqa"), "gpqaSrc", "LifeArchitect (valeur annoncée par le labo)")

    # ---------- LMArena : score Elo texte au dernier relevé, MMLU publié par LMSYS (2023-2024)
    lm = load("lmarena")
    for e in lm["rows"]:
        if e.get("elo_last") is None and e.get("mmlu") is None:
            continue
        rs = idx.find([e["name"]] + list(e.get("aliases") or []))
        lic = e.get("licence")
        op = None if not lic else lic.lower() != "proprietary"
        if not rs:
            if not e.get("first_date") or e["name"] in ("GPT-4 Turbo Preview (0125)", "GPT-4 Turbo Preview (1106)"):   # doublons de renommage LMArena
                continue
            rs = new(e["name"], lab(e.get("organisation"), e["name"]), e["first_date"], False, "date de première apparition dans LMArena (la sortie peut être antérieure)", "LMArena", op)
            if e.get("link"):
                rs[0]["refs"] = {"annonce": e["link"]}
        else:
            tag(rs, "LMArena")
        for r in rs:
            if e.get("elo_last") is not None and r.get("arena") is None:
                r["arena"] = round(e["elo_last"])
                r["arenaDate"] = e.get("elo_last_date")
            if r["open"] is None:
                r["open"] = op
        setm(rs, "mmlu", e.get("mmlu"), "mmluSrc", "LMArena / LMSYS (valeur reprise du leaderboard)")

    # ---------- Open LLM Leaderboard v1 : MMLU 5-shot mesuré (complément uniquement, pas de création)
    for e in load("openllm")["rows"]:
        rs = idx.find([e["name"]])
        if rs and setm(rs, "mmlu", e.get("mmlu"), "mmluSrc", "Open LLM Leaderboard v1 (mesuré, 5-shot)"):
            tag(rs, "OpenLLM")

    # ---------- Prix : llm-prices, genai-prices, LiteLLM (compléments), puis OpenRouter (complément + création)
    def fill_price(rs, pin, pout, note, vendor=None):
        """Complète un prix manquant. Le prix d'un hébergeur tiers n'est jamais attribué au créateur du modèle :
        ces offres-là ont leur propre ligne, créée par catalog.py."""
        n = 0
        for r in rs:
            if r["provider"] != vendor and lab(vendor) != r["creator"]:
                continue
            if r["era"] == era_arch and r["priceOut"] is None and pin is not None and pout is not None and (pin > 0 or pout > 0):
                r.update(priceIn=round(pin, 4), priceOut=round(pout, 4), priceNote=note)
                n += 1
        return n

    def fill_ctx(rs, ctx):
        for r in rs:
            if r["era"] == era_arch and r["ctx"] is None and ctx:
                r["ctx"] = int(ctx)

    for e in load("llmprices")["rows"]:
        rs = idx.find([e.get("name"), e["id"]])
        if rs and fill_price(rs, e.get("launchPriceIn"), e.get("launchPriceOut"), "premier prix connu de llm-prices.com", e.get("vendor")):
            tag(rs, "llm-prices")
    for e in load("prices_other")["rows"]:
        rs = idx.find([e.get("name"), e["id"]])
        if rs:
            if fill_price(rs, e.get("launchPriceIn"), e.get("launchPriceOut"), "premier prix connu de pydantic/genai-prices", e.get("provider")):
                tag(rs, "genai-prices")
            fill_ctx(rs, e.get("contextWindow"))
    for e in load("litellm")["rows"]:
        rs = idx.find([e["id"]])
        if not rs:
            continue
        fill_ctx(rs, e.get("firstMaxInputTokens") or e.get("maxInputTokens"))
        # les entrées déjà présentes dans le premier instantané (2023-09-30) portent des erreurs connues : prix ignorés
        if (e.get("firstSeenTag") or "") > "2023-09-30" and fill_price(rs, e.get("firstPriceIn"), e.get("firstPriceOut"), f"premier prix relevé par LiteLLM ({e['firstSeenTag']})", e.get("litellmProvider")):
            tag(rs, "LiteLLM")
    orr = load("openrouter")
    for e in orr["rows"]:
        if e.get("isVariant") or e.get("isFree") or e["creator"].startswith("~") or e["creator"] == "openrouter":
            continue
        first = e.get("firstSnapshotPriceOut") is not None
        pin, pout = (e["firstSnapshotPriceIn"], e["firstSnapshotPriceOut"]) if first else (e.get("priceIn"), e.get("priceOut"))
        when = e.get("firstSeenSnapshot") if first else orr.get("fetched")
        note = f"prix OpenRouter, route par défaut (relevé du {when})"
        short = re.sub(r"^[^:]+:\s+", "", e.get("name") or "")
        rs = idx.find([short, e["id"]], e.get("created"))
        if not rs:
            if e["creator"] not in OR_LABS or not e.get("created") or pin is None or pout is None or not (pin > 0 or pout > 0):
                continue
            rs = new(short or e["id"], lab(e["creator"]), e["created"], False, "date d'ajout à OpenRouter (proche de la sortie, non officielle)", "OpenRouter", e.get("openWeights"))
            rs[0].update(provider="OpenRouter", firstParty=False)
        if fill_price(rs, pin, pout, note, "OpenRouter"):
            tag(rs, "OpenRouter")
        fill_ctx(rs, e.get("firstSnapshotContextLength") or e.get("contextLength"))
        for r in rs:
            if r["open"] is None and e.get("openWeights"):
                r["open"] = True

    log["records créés à partir des jeux de données externes"].append(str(dict(made)))
    return {"epoch": ep.get("fetched"), "lmarena": lm.get("fetched"), "lifearchitect": la.get("fetched"), "openrouter": orr.get("fetched")}
