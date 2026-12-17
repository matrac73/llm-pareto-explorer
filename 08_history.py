"""Relevé des catalogues de prix, fournisseur par fournisseur, et de leurs archives → history/offers.jsonl, scores.jsonl.

Sources : Azure Retail Prices API (officiel), AWS Price List Bedrock (officiel, toutes les versions), models.dev,
LiteLLM, OpenRouter (modèles + endpoints par hébergeur), Artificial Analysis (archives mensuelles Wayback).

Usage : python 08_history.py [--backfill]     sans option : relevé du jour ; --backfill : rejoue aussi les archives
"""
import datetime, json, re, sys, time
import requests
from common import RAW, flight_text
from history import Offers, Scores

TODAY = datetime.date.today().isoformat()
BACK = "--backfill" in sys.argv
WB, CLOUD, EXT = RAW / "wb", RAW / "cloud", RAW / "ext"
for d in (WB, CLOUD, EXT):
    d.mkdir(parents=True, exist_ok=True)
S = requests.Session()
S.headers["User-Agent"] = "Mozilla/5.0 (compatible; llm-pareto/1.0)"
DEC = json.JSONDecoder()


def get(url, tries=4, timeout=180, ok404=False):
    for i in range(tries):
        try:
            r = S.get(url, timeout=timeout)
            if r.status_code == 200:
                return r
            if r.status_code == 404 and ok404:
                return None
        except requests.RequestException:
            pass
        time.sleep(6 * (i + 1))
    raise RuntimeError(f"inaccessible : {url[:120]}")


def wayback(prefix, url):
    """Un relevé par mois ; renvoie [(date, texte)]."""
    idx = WB / f"{prefix}.cdx.json"
    if not idx.exists():
        r = get(f"https://web.archive.org/cdx/search/cdx?url={url}&output=json&collapse=timestamp:6&filter=statuscode:200")
        idx.write_text(json.dumps([x[1] for x in r.json()[1:]]))
    for ts in json.loads(idx.read_text()):
        p = WB / f"{prefix}_{ts}.txt"
        if not p.exists():
            try:
                p.write_bytes(get(f"https://web.archive.org/web/{ts}id_/https://{url}").content)
                time.sleep(1.5)
            except RuntimeError as e:
                print("   ", e)
                continue
        b = p.read_bytes()
        if b[:4] == b"\x28\xb5\x2f\xfd":                     # certaines captures sont stockées compressées (zstd)
            import zstandard
            b = zstandard.ZstdDecompressor().decompressobj().decompress(b)
        yield f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}", b.decode("utf-8", errors="replace")


# ---------------------------------------------------------------- Noms de fournisseurs (même entité = même nom partout)
PROV = {
    "azure": "Microsoft Azure", "azure_ai": "Microsoft Azure", "azure_text": "Microsoft Azure", "azure-cognitive-services": "Microsoft Azure", "microsoft azure": "Microsoft Azure", "microsoft": "Microsoft Azure",
    "amazon bedrock latency optimized": "Amazon Bedrock", "amazon bedrock standard": "Amazon Bedrock", "amazon-bedrock": "Amazon Bedrock", "bedrock": "Amazon Bedrock", "bedrock_converse": "Amazon Bedrock", "bedrock_mantle": "Amazon Bedrock", "amazon_nova": "Amazon Bedrock",
    "google": "Google", "google-vertex": "Google", "google-vertex-anthropic": "Google", "gemini": "Google", "google vertex": "Google", "google ai studio": "Google",
    "openai": "OpenAI", "text-completion-openai": "OpenAI", "anthropic": "Anthropic", "mistral": "Mistral", "codestral": "Mistral", "text-completion-codestral": "Mistral",
    "xai": "xAI", "spacexai": "xAI", "deepseek": "DeepSeek", "cohere": "Cohere", "cohere_chat": "Cohere", "ai21": "AI21 Labs", "ai21 labs": "AI21 Labs",
    "alibaba": "Alibaba Cloud", "alibaba-cn": "Alibaba Cloud (Chine)", "dashscope": "Alibaba Cloud", "qwencloud": "Alibaba Cloud", "qwen_ai_platform": "Alibaba Cloud", "alibaba cloud": "Alibaba Cloud", "alibaba cloud int.": "Alibaba Cloud",
    "moonshotai": "Kimi", "moonshotai-cn": "Kimi (Chine)", "moonshot": "Kimi", "moonshot ai": "Kimi", "kimi": "Kimi", "zai": "Zai", "z.ai": "Zai", "z-ai": "Zai", "zhipuai": "Zai (Chine)", "bigmodel": "Zai (Chine)",
    "minimax": "MiniMax", "minimax-cn": "MiniMax (Chine)", "meta": "Meta", "meta_llama": "Meta", "perplexity": "Perplexity", "inception": "Inception", "text-completion-inception": "Inception", "upstage": "Upstage",
    "stepfun": "StepFun (Chine)", "stepfun-ai": "StepFun", "xiaomi": "Xiaomi", "xiaomi_mimo": "Xiaomi", "tencent-tokenhub": "Tencent", "tencent": "Tencent", "volcengine": "Volcengine (ByteDance)", "byteplus": "BytePlus (ByteDance)", "seed": "BytePlus (ByteDance)",
    "thinkingmachines": "Thinking Machines", "thinking machines": "Thinking Machines", "arcee": "Arcee AI", "arcee ai": "Arcee AI", "sakana": "Sakana AI", "sarvam": "Sarvam AI", "sarvam ai": "Sarvam AI", "longcat": "Meituan", "sensenova": "SenseTime", "poolside": "Poolside", "bailing": "InclusionAI", "inclusionai": "InclusionAI", "liquid": "Liquid AI", "liquid ai": "Liquid AI", "reka ai": "Reka AI", "reka": "Reka AI", "agnes": "Agnes AI", "reflection": "Reflection", "gigachat": "GigaChat", "huawei-maas": "Huawei Cloud", "huawei_maas": "Huawei Cloud", "nvidia": "NVIDIA", "nvidia_nim": "NVIDIA", "nvidia ngc": "NVIDIA", "cognition": "Cognition",
    "deepinfra": "DeepInfra", "togetherai": "Together AI", "together_ai": "Together AI", "together": "Together AI", "together.ai": "Together AI", "together ai": "Together AI",
    "fireworks-ai": "Fireworks", "fireworks_ai": "Fireworks", "fireworks": "Fireworks", "groq": "Groq", "cerebras": "Cerebras", "sambanova": "SambaNova", "nebius": "Nebius", "nebius token factory": "Nebius",
    "novita-ai": "Novita", "novita": "Novita", "novitaai": "Novita", "siliconflow": "SiliconFlow", "siliconflow-cn": "SiliconFlow (Chine)", "hyperbolic": "Hyperbolic", "parasail": "Parasail", "baseten": "Baseten",
    "databricks": "Databricks", "snowflake-cortex": "Snowflake", "snowflake": "Snowflake", "cloudflare-workers-ai": "Cloudflare", "cloudflare": "Cloudflare", "replicate": "Replicate", "anyscale": "Anyscale", "lambda_ai": "Lambda", "lambda": "Lambda", "lambda labs": "Lambda",
    "lepton ai": "Lepton AI", "lepton": "Lepton AI", "friendli": "FriendliAI", "friendliai": "FriendliAI", "gmicloud": "GMI", "gmi": "GMI", "gmicloud": "GMI", "wandb": "CoreWeave", "coreweave": "CoreWeave", "weights & biases": "CoreWeave", "crusoe": "Crusoe", "digitalocean": "DigitalOcean", "gradient_ai": "DigitalOcean",
    "scaleway": "Scaleway", "ovhcloud": "OVHcloud", "oci": "Oracle Cloud", "watsonx": "IBM watsonx", "sap-ai-core": "SAP AI Core", "vultr": "Vultr", "nscale": "Nscale", "io-net": "io.net", "io.net": "io.net", "chutes": "Chutes", "inference": "Inference.net", "inference.net": "Inference.net", "inferencenet": "Inference.net",
    "nearai": "NEAR AI", "phala": "Phala", "tinfoil": "Tinfoil", "venice": "Venice", "modal": "Modal", "modular": "Modular", "wafer.ai": "Wafer", "wafer": "Wafer", "lithosai": "LithosAI", "primalabs": "PrimaLabs", "inco": "Inco", "makora": "Makora", "morph": "Morph", "lyceum": "Lyceum", "evroc": "evroc", "stackit": "STACKIT", "regolo-ai": "Regolo AI", "infomaniak": "Infomaniak", "berget": "Berget.AI", "hetzner": "Hetzner", "greenpt": "GreenPT", "doubleword": "Doubleword", "featherless_ai": "Featherless", "featherless": "Featherless", "ollama-cloud": "Ollama Cloud", "synthetic": "Synthetic", "neuralwatt": "Neuralwatt", "qiniu-ai": "Qiniu", "tensorx": "TensorX", "tenstorrent": "Tenstorrent", "verda": "Verda", "aiand": "ai&", "streamlake": "StreamLake", "sail": "Sail", "akashml": "AkashML", "atlascloud": "AtlasCloud", "mancer": "Mancer", "mancer 2": "Mancer", "kluster.ai": "kluster.ai", "centml": "CentML", "octoai": "OctoAI", "predibase": "Predibase", "simplismart": "Simplismart", "clarifai": "Clarifai", "eigen ai": "Eigen AI", "lightning ai": "Lightning AI", "compactifai": "CompactifAI", "public ai": "Public AI", "publicai": "Public AI", "bitdeer ai": "Bitdeer AI", "ionstream": "Ionstream", "ambient": "Ambient", "hpc-ai": "HPC-AI", "runcrate": "Runcrate", "meganova": "Meganova", "gnani": "Gnani AI", "tensormesh": "Tensormesh", "libertai": "LibertAI", "llamagate": "LlamaGate", "zerogpu": "ZeroGPU", "openinfer": "OpenInfer",
}
# Écartés : passerelles et revendeurs multi-modèles (ils recopient le prix d'un autre), abonnements « coding plan »,
# exécution locale. OpenRouter est suivi à part, car ses archives remontent à 2023.


def prov(x):
    return PROV.get((x or "").strip().lower())


BAD = re.compile(r"embed|deepgram|\baura-|melotts|smart-turn|\bbge|\bgte-|-aud\d|banana|reranker|rerank|whisper|\btts\b|transcri|realtime|audio|image|imagen|\bvideo|veo|sora|dall-?e|flux|moderation|guard|\bocr\b|speech|voxtral|lyria|robotics|sonic|canvas|reel|live-|-live|safeguard|translate|music|diffusion|fine-?tun|\bft[:-]|computer-use|search-preview|deep-research|native-audio|customtools", re.I)


# ---------------------------------------------------------------- Azure : API officielle des prix de détail
AZ_SKIP = re.compile(r"batch|\bcd\b|cach|cchd|\bch inp|\bft\b|ft(regnl|glbl)|fine|train|hosting|\bpp\b|priority|audio|\baud\b|\bimg\b|image|\brt\b|embed|grader|\bwr\b|cdwr|flex|\bfl\b|\bRFT\b|\bSFT\b|prefill|sample|pages|search|units?$|characters|calls|longco|\bloco\b|\bL\b( 1M)?$|rerank|parser|realtime|transcribe|tts|vision|\bmm\b|model [a-z0-9]{1,2}\b|web ground|decision|\bdev\b|computer", re.I)
AZ_DIR = [("out", re.compile(r"[\s\-](outpt|outp|output|opt|out)(?=[\s\-]|$)", re.I)), ("in", re.compile(r"[\s\-](inpt|inp|input|in)(?=[\s\-]|$)", re.I))]
AZ_SCOPE = [(0, re.compile(r"[\s\-](glbl|global|gl)(?=[\s\-]|$)", re.I)), (1, re.compile(r"[\s\-](us[\s\-]+dz|dzone|data ?zone|dz)(?=[\s\-]|$)", re.I)), (2, re.compile(r"[\s\-](regnl|regional|regn|rgnl|rg)(?=[\s\-]|$)", re.I))]


def az_name(product, s):
    s = re.sub(r"\b(std|shco|shortco)\b", " ", s, flags=re.I)
    s = re.sub(r"[\s\-]+$", "", re.sub(r"\s+", " ", s)).strip()
    if product in ("Azure OpenAI GPT5", "Azure OpenAI GPT6"):
        s = re.sub(r"^gpt[\s\-]*", "", s, flags=re.I)
        s = re.sub(r"^([56])([1-9]) ?(?=[a-z])", r"\1.\2 ", s)
        return "GPT-" + s.replace("-", " ") if re.match(r"\d", s) else None
    if product.startswith("Azure OpenAI"):
        s = re.sub(r"^az-", "", s, flags=re.I).replace("gpt35", "gpt-35").replace("GPT35", "gpt-35").replace("GPT4", "gpt-4")
        s = re.sub(r"gpt[\s\-]35", "GPT-3.5", s, flags=re.I)
        s = re.sub(r"-?(4k|8k|128k)\b", "", s, flags=re.I).replace("turbo4K", "turbo").replace("turbo128K", "turbo").replace("turbo16K", "turbo-16k")
        return re.sub(r"^gpt[\s\-]", "GPT-", s, flags=re.I)
    if product == "Azure Deepseek Models":
        return s if s.startswith("MAI") else "DeepSeek " + s.replace("V4.1Flash", "V4.1 Flash").replace("Flash1017", "Flash 1017").replace(" SP", " Speciale")
    if product == "Azure Grok Models":
        s = re.sub(r"^grok[\s\-]*", "", s, flags=re.I)
        return "Grok " + {"4.2": "4.20", "4.1": "4.1 Fast"}.get(s, s)
    if product == "Azure Kimi":
        return "Kimi " + re.sub(r"^kimi ", "", s, flags=re.I).replace("3.1 Pro", "K3.1 Pro").replace("KK", "K").replace("K2.5 Thinking", "K2.5").replace("K2.6 Thinking", "K2.6")
    if product == "Azure Mistral Models":
        return {"Large 3": "Mistral Large 3", "Large 4": "Mistral Large 4", "MM3.5": "Mistral Medium 3.5"}.get(s, s)
    if product in ("Azure Fireworks Models", "Azure Baseten Models"):
        s = re.sub(r"^FW ", "", s)
        s = re.sub(r"^DS[\s\-]", "DeepSeek ", s)
        s = re.sub(r"^V4", "DeepSeek V4", s).replace("Flash1017", "Flash 1017")
        return {"MiniMax 3": "MiniMax M3", "NVIDIA Nemotron 3U": "Nemotron 3 Ultra", "NVIDIA Nemotron 3.5 LN": "Nemotron 3.5 Lightning"}.get(s, s)
    if product == "MAI Models":
        return s if s.upper().startswith("MAI") else "MAI " + s
    return s


def azure(of):
    items, u = [], "https://prices.azure.com/api/retail/prices?$filter=serviceName eq 'Foundry Models'"
    while u:
        j = get(u).json()
        items += j["Items"]
        u = j.get("NextPageLink")
    best = {}
    for i in items:
        if i["type"] != "Consumption" or i["unitOfMeasure"] not in ("1K", "1M") or i["retailPrice"] <= 0:
            continue
        pn, mn = i["productName"], re.sub(r"\s*(1M )?Tokens$", "", i["meterName"]).strip()
        if not re.search(r"OpenAI(?! Media| Emb| PP)|Models|Kimi", pn) or "Media" in pn or pn == "FT Models" or AZ_SKIP.search(mn):
            continue
        d = next((k for k, rx in AZ_DIR if rx.search(mn)), None)
        if not d:
            continue
        sc, name = 3, mn
        for k, rx in AZ_SCOPE:
            if rx.search(mn):
                sc, name = k, rx.sub(" ", name)
                break
        for _, rx in AZ_DIR:
            name = rx.sub(" ", name)
        name = az_name(pn, name)
        if not name or BAD.search(name):
            continue
        price = i["retailPrice"] * (1000 if i["unitOfMeasure"] == "1K" else 1)
        via = "Fireworks" if "Fireworks" in pn else "Baseten" if "Baseten" in pn else None
        b = best.setdefault((re.sub(r"\s+", " ", name).strip(), via), {}).setdefault(sc, {}).setdefault(d, [])
        b.append((i["effectiveStartDate"][:10], price, i["armRegionName"]))
    n = 0
    for (name, via), scopes in best.items():
        for sc in sorted(scopes):                     # offre Global d'abord, puis Data Zone, puis régionale
            if {"in", "out"} <= set(scopes[sc]):
                g = scopes[sc]
                def pick(L):                          # tarif de base : région US si possible, sinon le plus bas
                    us = [x for x in L if "us" in x[2]] or L
                    return min(us, key=lambda x: x[1])[1]
                pin, pout = pick(g["in"]), pick(g["out"])
                start = min(d for L in g.values() for d, _, _ in L)
                meta = dict(name=name, tier=["Global", "Data Zone", "Régional", None][sc], via=via)
                of.see("Azure", "Microsoft Azure", name, min(start, TODAY), pin, pout, **meta)
                of.see("Azure", "Microsoft Azure", name, TODAY, pin, pout, **meta)
                n += 1
                break
    print(f"  Azure : {len(items)} tarifs lus, {n} modèles de texte")


# ---------------------------------------------------------------- AWS : liste de prix officielle Bedrock, versions comprises
AWS_IN = re.compile(r"^(text )?input tokens?( global)?$|^inputtokencount", re.I)
AWS_OUT = re.compile(r"^(text )?output tokens?( global)?$|^outputtokencount", re.I)
AWS_SKIP = re.compile(r"batch|flex|priority|cache|reserved|long|latency|custom|provisioned|_lctx|optimi", re.I)


def aws(of):
    base = "https://pricing.us-east-1.amazonaws.com"
    tot = 0
    for svc in ("AmazonBedrock", "AmazonBedrockFoundationModels", "AmazonBedrockService"):
        idx = get(f"{base}/offers/v1.0/aws/{svc}/index.json").json()
        for v, o in idx["versions"].items():
            cur = v == idx["currentVersion"]
            if not (BACK or cur):
                continue
            p = CLOUD / f"aws_{svc}_{v}.json"
            if not p.exists():
                p.write_bytes(get(base + o["offerVersionUrl"], timeout=400).content)
            d = json.loads(p.read_text(encoding="utf-8"))
            date = f"{v[:4]}-{v[4:6]}-{v[6:8]}"
            acc = {}
            for sku, prod in d["products"].items():
                a = prod["attributes"]
                name = a.get("model") or a.get("titanModel") or re.sub(r"\s*\((Amazon Bedrock|Bedrock) Edition\)$", "", a.get("servicename", ""))
                ut = a.get("usagetype", "")
                it = a.get("inferenceType") or re.sub(r"^.*MP:[A-Z0-9]+_", "", ut).split("-")[0]
                if not name or name.startswith("Amazon Bedrock") or BAD.search(name) or AWS_SKIP.search(it + " " + ut + " " + str(a.get("feature"))):
                    continue
                dr = "in" if AWS_IN.match(it) else "out" if AWS_OUT.match(it) else None
                term = next(iter(d["terms"].get("OnDemand", {}).get(sku, {}).values()), None)
                if not dr or not term:
                    continue
                pd = next(iter(term["priceDimensions"].values()))
                usd, unit = float(pd["pricePerUnit"].get("USD", 0)), pd["unit"] + " " + pd["description"]
                if usd <= 0:
                    continue
                if re.search(r"1M tokens|million", unit, re.I):
                    k = 1
                elif re.search(r"1K tokens|1,?000|per 1K", unit, re.I):
                    k = 1000
                else:
                    k = 1 if svc.endswith("FoundationModels") else 1000
                acc.setdefault(name, {}).setdefault(dr, []).append((a.get("regionCode") not in ("us-east-1", "us-west-2"), usd * k))
            for name, g in acc.items():
                if {"in", "out"} <= set(g):
                    pin, pout = min(g["in"])[1], min(g["out"])[1]
                    nm = re.sub(r"^(OpenAI|xai\.|google\.|openai\.)\s*", "", name)
                    for dt in ([date, TODAY] if cur else [date]):
                        of.see("AWS", "Amazon Bedrock", nm, dt, pin, pout, name=nm)
                    tot += cur
    print(f"  AWS Bedrock : {tot} modèles de texte au tarif courant")


# ---------------------------------------------------------------- models.dev
def modelsdev_one(of, d, date):
    n = 0
    for pk, p in d.items():
        pr = prov(pk)
        if not pr:
            continue
        for mid, m in (p.get("models") or {}).items():
            c = m.get("cost") or {}
            out = (m.get("modalities") or {}).get("output") or ["text"]
            if c.get("input") is None or c.get("output") is None or "text" not in out or BAD.search(mid):
                continue
            rel = m.get("release_date") or None
            of.see("models.dev", pr, mid, date, c["input"], c["output"], name=m.get("name"), rel=rel if rel and len(rel) >= 7 else None,
                   open=m.get("open_weights"), ctx=(m.get("limit") or {}).get("context") or None, reas=m.get("reasoning"))
            n += 1
    return n


def modelsdev(of):
    if BACK:
        for date, txt in wayback("mdev", "models.dev/api.json"):
            try:
                modelsdev_one(of, json.loads(txt), date)
            except ValueError:
                print("    models.dev illisible", date)
    n = modelsdev_one(of, get("https://models.dev/api.json").json(), TODAY)
    print(f"  models.dev : {n} offres chez les fournisseurs suivis")


# ---------------------------------------------------------------- LiteLLM
def litellm_one(of, d, date):
    n = 0
    for k, v in d.items():
        if not isinstance(v, dict) or v.get("mode", "chat") not in ("chat", "completion", "responses"):
            continue
        lp = v.get("litellm_provider") or ""
        pr = "Google" if lp.startswith("vertex_ai") else prov(lp)
        pin, pout = v.get("input_cost_per_token"), v.get("output_cost_per_token")
        if not pr or pin is None or pout is None or BAD.search(k) or isinstance(pin, str) or isinstance(pout, str):
            continue
        if pr in ("OpenAI", "Google") and k.startswith("ft:"):
            continue
        mid = re.sub(rf"^{re.escape(lp)}/", "", k)
        if re.match(r"^(azure|azure_ai|bedrock|bedrock_mantle)/?(eu|us|apac|us-gov|global|global-standard|mantle|[a-z]{2}-[a-z]+-\d)/", k) or re.match(r"^(us|eu|apac|jp|au|ca|global|us-gov)\.", mid) or "commitment" in k:
            continue                                        # déclinaisons régionales d'une même offre
        if lp == "fireworks_ai" and "/models/" in mid:
            mid = mid.split("/models/")[-1]
        of.see("LiteLLM", pr, mid.split("/", 1)[-1] if lp.startswith("vertex_ai") else mid, date, pin * 1e6, pout * 1e6, ctx=v.get("max_input_tokens") if isinstance(v.get("max_input_tokens"), int) else None)
        n += 1
    return n


def litellm(of):
    if BACK:
        for p in sorted(EXT.glob("litellm_20*.json")):
            litellm_one(of, json.loads(p.read_text(encoding="utf-8")), p.name[8:18])
    d = get("https://raw.githubusercontent.com/BerriAI/litellm/main/model_prices_and_context_window.json").json()
    print(f"  LiteLLM : {litellm_one(of, d, TODAY)} offres chez les fournisseurs suivis")


# ---------------------------------------------------------------- OpenRouter : catalogue, archives, et hébergeurs par modèle
def openrouter_one(of, d, date):
    n = 0
    for m in d.get("data", []):
        mid, pr = m.get("id", ""), m.get("pricing") or {}
        if ":" in mid or mid.startswith(("openrouter/", "~")) or BAD.search(mid):
            continue
        try:
            pin, pout = float(pr.get("prompt")) * 1e6, float(pr.get("completion")) * 1e6
        except (TypeError, ValueError):
            continue
        cr = m.get("created")
        of.see("OpenRouter", "OpenRouter", mid, date, pin, pout, name=re.sub(r"^[^:]+:\s+", "", m.get("name") or "") or None,
               ctx=m.get("context_length") if isinstance(m.get("context_length"), int) else None, added=datetime.date.fromtimestamp(cr).isoformat() if cr else None,
               open=True if m.get("hugging_face_id") else None)
        n += 1
    return n


def openrouter(of):
    if BACK:
        for p in sorted(EXT.glob("wayback_openrouter_*.json")):
            ts = p.stem.split("_")[-1]
            try:
                openrouter_one(of, json.loads(p.read_text(encoding="utf-8")), f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}")
            except ValueError:
                print("    OpenRouter illisible", ts)
    d = get("https://openrouter.ai/api/v1/models").json()
    n, ne, ko = openrouter_one(of, d, TODAY), 0, 0
    for m in d["data"]:
        mid = m["id"]
        if ":" in mid or mid.startswith(("openrouter/", "~")) or BAD.search(mid):
            continue
        try:
            r = S.get(f"https://openrouter.ai/api/v1/models/{mid}/endpoints", timeout=40)
            eps = r.json()["data"]["endpoints"]
        except (requests.RequestException, ValueError, KeyError):
            ko += 1
            continue
        low = {}
        for e in eps:
            pr = prov(e.get("provider_name"))
            if pr and pr != "OpenRouter" and "flex" not in (e.get("tag") or "") and "priority" not in (e.get("tag") or ""):
                c = (float(e["pricing"]["completion"]) * 1e6, float(e["pricing"]["prompt"]) * 1e6, e.get("context_length"))
                low[pr] = min(low.get(pr, c), c, key=lambda x: x[:2])
        for pr, (pout, pin, ctx) in low.items():
            of.see("OpenRouter-endpoints", pr, mid, TODAY, pin, pout, name=re.sub(r"^[^:]+:\s+", "", m.get("name") or "") or None, ctx=ctx)
            ne += 1
        time.sleep(0.15)
    print(f"  OpenRouter : {n} modèles, {ne} offres d'hébergeurs ({ko} fiches en échec)")


# ---------------------------------------------------------------- Artificial Analysis : archives mensuelles
USEFUL = {"intelligenceIndex", "intelligence_index", "quality_index", "host_models", "host_model", "host_model_string", "pricing"}


def biggest(text, *keys):
    best = []
    for k in keys:
        for m in re.finditer(rf'"{k}":(?=\[\{{)', text):
            try:
                v = DEC.raw_decode(text[m.end():m.end() + 30_000_000])[0]
            except ValueError:
                continue
            if len(v) > len(best) and isinstance(v[0], dict) and USEFUL & set(v[0]):
                best = v
    return best


def g(d, *ks):
    for k in ks:
        if isinstance(d, dict) and d.get(k) is not None and d[k] != "$undefined":
            return d[k]
    return None


def aa_version(text, date):
    """Version de l'Intelligence Index affichée sur la page (v4.3, v5…) ; à défaut, le mois du relevé."""
    v = re.findall(r"Intelligence Index v(\d+(?:\.\d+)?)", text)
    return "v" + max(set(v), key=v.count) if v else "?"


def aa_scores(m, ver):
    """Métriques d'un modèle AA, quelle que soit l'époque du format (fractions ramenées en %)."""
    sc = m.get("scores") or {}
    pc = lambda v: None if v is None else round(v * 100, 2)
    out = {"gpqa": pc(g(m, "gpqa") if g(m, "gpqa") is not None else sc.get("gpqa-diamond")), "hle": pc(g(m, "hle") if g(m, "hle") is not None else sc.get("humanitys-last-exam")),
           "mmluPro": pc(g(m, "mmlu_pro", "mmluPro") if g(m, "mmlu_pro", "mmluPro") is not None else sc.get("mmlu-pro")), "mmlu": pc(g(m, "mmlu_aa", "mmlu")),
           "quality": g(m, "quality_index", "quality_index_aa")}
    ix = g(m, "intelligence_index", "intelligenceIndex")
    est = 1 if m.get("intelligenceIndexIsEstimated") else 0
    if ix is None:
        ix, est = g(m, "estimated_intelligence_index"), 1
    if ix is not None:
        out["aa"] = [round(float(ix), 2), ver, est]         # valeur, version de l'index, 1 = estimée par AA
    if isinstance(m.get("intelligenceIndexCostPerTask"), (int, float)):
        out["cost"] = [round(float(m["intelligenceIndexCostPerTask"]), 4), ver]
    return out


def aa_host(x):
    return None if not x or x in ("ZenMux", "vLLM", "Self hosted", "NVIDIA NGC (Demo)", "Blackbox AI") else prov(x) or x


def aa(of, sc):
    # relevé du jour : lignes lues par 01_scrape_aa.py
    cur = json.loads((RAW / "aa.json").read_text(encoding="utf-8"))
    for r in cur["rows"]:
        nm = r["model"] + (f" ({r['effort']})" if r["effort"] else "")
        sc.see("AA", nm, cur["fetched"], {"aa": [round(r["aa5"], 2), "v" + cur["indexVersion"].lstrip("v").rsplit(".", 1)[0], 0] if r["aa5"] is not None else None, "cost": [round(r["costTask"], 4), "v" + cur["indexVersion"].lstrip("v").rsplit(".", 1)[0]] if r["costTask"] is not None else None, "gpqa": r["gpqaAA"] * 100 if r["gpqaAA"] is not None else None}, name=nm, lab=r["creator"], rel=r["release"], open=r["open"], ctx=r["ctx"])
        pr = aa_host(r["provider"])
        if pr:
            of.see("AA", pr, r["aaLabel"], cur["fetched"], r["priceIn"], r["priceOut"], name=r["aaLabel"], rel=r["release"], ttft=r["ttft"] and round(r["ttft"], 2), perfDate=cur["fetched"] if r["ttft"] else None)
    if not BACK:
        return
    for kind, url in (("aam", "artificialanalysis.ai/leaderboards/models"), ("aap", "artificialanalysis.ai/leaderboards/providers")):
        for date, html in wayback(kind, url):
            t = flight_text(html)
            rows = biggest(t, "hostsModels", "modelApiEndpoints", "initialRows", "rows") if kind == "aap" else []
            models = biggest(t, "models", "initialModels")
            ver = aa_version(html, date)
            byid = {}
            for m in models:
                if not isinstance(m, dict) or not m.get("slug") or not m.get("name"):
                    continue
                byid[m.get("id")] = m
                ow = g(m, "is_open_weights", "isOpenWeights")
                if ow is None and m.get("open_weights"):
                    ow = "propriet" not in str(m["open_weights"]).lower()
                lab = g(m, "modelCreatorName") or g(m.get("model_creators") or m.get("creator") or {}, "name")
                if isinstance(m.get("release"), dict):      # format de décembre 2026 : nom complet dans shortName
                    m["name"] = m.get("shortName") or m["name"]
                sc.see("AA", m["name"], date, aa_scores(m, ver), name=m["name"], lab=lab, rel=g(m, "release_date", "releaseDate"), open=ow,
                       ctx=g(m, "context_window_tokens", "contextWindowTokens"))
            ne = 0
            if not rows:                                    # anciens formats : offres imbriquées dans chaque modèle
                rows = [dict(h, model=m) for m in models if isinstance(m, dict) for h in (m.get("host_models") or []) if isinstance(h, dict)]
            for r in rows:
                h = r.get("host_model") if isinstance(r.get("host_model"), dict) else r
                m = r.get("model") if isinstance(r.get("model"), dict) else byid.get(r.get("model_id")) or {}
                pr_raw = g(r.get("host") if isinstance(r.get("host"), dict) else {}, "name") or (h.get("host_model_string") or "_").split("_")[0]
                pr = aa_host(pr_raw)
                price = r.get("pricing") or {}
                pin = g(h, "price_1m_input_tokens", "price1mInputTokens") if not price else price.get("price1mInputTokens")
                pout = g(h, "price_1m_output_tokens", "price1mOutputTokens") if not price else price.get("price1mOutputTokens")
                name = g(m, "name") or g(r, "label")
                if not pr or not name or h.get("deleted") or pin is None or pout is None:
                    continue
                perf = r.get("performance") or r.get("timescaleData") or {}
                ttft = g(perf, "medianTimeToFirstAnswerTokenSeconds", "median_time_to_first_answer_token_seconds", "median_time_to_first_answer_token", "medianTimeToFirstTokenSeconds", "median_time_to_first_chunk_seconds", "median_time_to_first_token_seconds")
                spd = g(perf, "medianOutputTokensPerSecond", "median_output_speed", "median_output_tokens_per_second", "median_throughput_tokens_per_second")
                slug = m.get("slug") or name
                var = h.get("model_name_appendage")
                of.see("AA", pr, name + (f" {var}" if var and "Studio" not in var and "Vertex" not in var else ""), date, pin, pout, name=name, rel=g(m, "release_date", "releaseDate"),
                       slug=slug, ttft=round(ttft, 2) if ttft else None, speed=round(spd, 1) if spd else None, perfDate=date if (ttft or spd) else None)
                ne += 1
            print(f"    AA {kind} {date} : {len(models)} modèles, {ne} offres, index {ver}")


def main():
    of, sc, fails = Offers(), Scores(), []
    for name, fn in (("Azure", azure), ("AWS", aws), ("models.dev", modelsdev), ("LiteLLM", litellm), ("OpenRouter", openrouter)):
        try:
            fn(of)
        except Exception as e:                                # une source en panne ne bloque pas les autres
            fails.append(name)
            print(f"  ÉCHEC {name} : {e!r}"[:300])
    aa(of, sc)
    new, chg = of.save()
    ns = sc.save()
    print(f"history/offers.jsonl : {len(of.d)} offres ({new} nouvelles, {chg} changements de prix) | scores.jsonl : {len(sc.d)} modèles ({ns} nouveaux)")
    if fails:
        print("sources en échec :", ", ".join(fails))


if __name__ == "__main__":
    main()
