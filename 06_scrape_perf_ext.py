"""Sources externes de performance historique (aucune valeur inventée : absent = null).

Produit :
  raw/ext_epoch.json          Epoch AI Benchmarking Hub (GPQA Diamond, MMLU, ECI) + dates de sortie
  raw/ext_lmarena.json        LMArena / Chatbot Arena, classement texte "overall", historique 2023 -> aujourd'hui
  raw/ext_lifearchitect.json  LifeArchitect.ai Models Table (Google Sheet public)
  raw/ext_openllm.json        Hugging Face Open LLM Leaderboard v1 (archive), modèles officiels de labos

Téléchargements bruts mis en cache dans raw/ext/. `--refresh` force le re-téléchargement.
"""
import csv, datetime, io, json, re, sys, time, zipfile
from collections import defaultdict

import requests

import common
from common import RAW, dump, fetch

EXT = RAW / "ext"
EXT.mkdir(parents=True, exist_ok=True)
REFRESH = "--refresh" in sys.argv
TODAY = datetime.date.today().isoformat()


# ---------------------------------------------------------------- utilitaires
def fetch_bin(url: str, cache, refresh: bool = REFRESH) -> bytes | None:
    """GET binaire avec cache disque. None si indisponible (rien n'est mis en cache dans ce cas)."""
    if cache.exists() and cache.stat().st_size and not refresh:
        return cache.read_bytes()
    for attempt in range(4):
        try:
            r = common._session.get(url, timeout=300)
        except requests.RequestException:
            time.sleep(2 * (attempt + 1))
            continue
        if r.status_code == 200:
            cache.write_bytes(r.content)
            return r.content
        if r.status_code in (401, 403, 404):
            print(f"  ! {r.status_code} {url}")
            return None
        time.sleep(3 * (attempt + 1))
    return None


def fetch_text(url: str, name: str) -> str | None:
    return fetch(url, EXT / name, refresh=REFRESH)


def num(v):
    """Nombre ou None. Accepte '1,234', '85.6%', ' 7 '. Tout le reste -> None."""
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return None if v != v else v  # NaN
    s = str(v).strip().replace(",", "").rstrip("%").strip()
    if not s or s in {"-", "–", "—", "nan", "NaN", "N/A", "n/a"}:
        return None
    try:
        f = float(s)
    except ValueError:
        return None
    return int(f) if f.is_integer() and "." not in s and "e" not in s.lower() else f


def pct(v, nd=2):
    """Fraction 0-1 -> pourcentage 0-100."""
    f = num(v)
    return None if f is None else round(f * 100, nd)


def clean(s):
    s = s.strip() if isinstance(s, str) else ""
    return s or None


def rows_of(text: str):
    return list(csv.DictReader(io.StringIO(text)))


def toks(s: str):
    """Clé de rapprochement insensible à l'ordre et à la ponctuation."""
    return tuple(sorted(re.findall(r"[a-z0-9]+", s.lower())))


# ---------------------------------------------------------------- 1. Epoch AI
EPOCH_ZIP = "https://epoch.ai/data/benchmark_data.zip"
EPOCH_ALL = "https://epoch.ai/data/all_ai_models.csv"


def build_epoch():
    raw = fetch_bin(EPOCH_ZIP, EXT / "epoch_benchmark_data.zip")
    if not raw:
        print("Epoch : zip non obtenu")
        return None
    z = zipfile.ZipFile(io.BytesIO(raw))
    rd = lambda n: rows_of(z.read(n).decode("utf-8-sig"))
    meta = {r["model_version"]: r for r in rd("model_metadata.csv") if r["model_version"]}
    group_of = lambda mv: (meta.get(mv, {}).get("model_group") or mv)

    models = {}

    def row(name):
        return models.setdefault(name, {
            "name": name, "organisation": None, "country": None, "release_date": None,
            "release_date_source": None, "accessibility": None, "parameters": None,
            "gpqa_diamond": None, "gpqa_diamond_model_version": None, "gpqa_diamond_stderr": None,
            "gpqa_diamond_n_runs": 0, "gpqa_diamond_runs": [],
            "mmlu": None, "mmlu_shots": None, "mmlu_source": None, "mmlu_entries": [],
            "eci": None, "eci_ci_low": None, "eci_ci_high": None, "model_versions": [],
        })

    def fill(m, mv=None, org=None, country=None, date=None, src=None):
        md = meta.get(mv or "", {})
        m["organisation"] = m["organisation"] or clean(org) or clean(md.get("organization"))
        m["country"] = m["country"] or clean(country) or clean(md.get("country"))
        m["accessibility"] = m["accessibility"] or clean(md.get("accessibility"))
        d = clean(date) or clean(md.get("date"))
        if d and not m["release_date"]:
            m["release_date"], m["release_date_source"] = d[:10], src
        if mv and mv not in m["model_versions"]:
            m["model_versions"].append(mv)

    # GPQA Diamond : une ligne par version/réglage de raisonnement -> on garde le meilleur run par modèle
    for r in rd("gpqa_diamond.csv"):
        mv = r["Model version"]
        score = pct(r.get("Best score (across scorers)") or r.get("mean_score"))
        if not mv or score is None:
            continue
        m = row(group_of(mv))
        fill(m, mv, r.get("Organization"), r.get("Country"), r.get("Release date"), "epoch benchmark hub")
        m["gpqa_diamond_runs"].append({"model_version": mv, "score": score, "stderr": pct(r.get("stderr")),
                                       "release_date": clean(r.get("Release date")),
                                       "run_started": clean((r.get("Started at") or "")[:10])})
    for m in models.values():
        runs = sorted(m["gpqa_diamond_runs"], key=lambda x: -x["score"])
        m["gpqa_diamond_runs"] = runs
        if runs:
            b = runs[0]
            m.update(gpqa_diamond=b["score"], gpqa_diamond_model_version=b["model_version"],
                     gpqa_diamond_stderr=b["stderr"], gpqa_diamond_n_runs=len(runs))

    # MMLU : résultats externes (papiers, HELM) ; plusieurs entrées par modèle (0-shot / 5-shot, sources)
    for r in rd("mmlu_external.csv"):
        score = pct(r.get("EM"))
        if score is None:
            continue
        mv = clean(r.get("Model version"))
        name = group_of(mv) if mv else clean(r.get("Name"))
        if not name:
            continue
        m = row(name)
        fill(m, mv, r.get("Organization"), r.get("Country"), r.get("Release date"), "epoch benchmark hub")
        m["mmlu_entries"].append({"score": score, "shots": num(r.get("Shots")), "label": clean(r.get("Name")),
                                  "model_version": mv, "source": clean(r.get("Source")),
                                  "source_link": clean(r.get("Source link")), "notes": clean(r.get("Notes"))})
    for m in models.values():
        e = m["mmlu_entries"]
        if e:
            five = [x for x in e if x["shots"] == 5]
            b = max(five or e, key=lambda x: x["score"])
            m.update(mmlu=b["score"], mmlu_shots=b["shots"], mmlu_source=b["source"])

    # Epoch Capabilities Index (bonus, même archive)
    try:
        for r in rd("epoch_capabilities_index/eci_scores.csv"):
            name = clean(r.get("Model"))
            if name in models:
                m = models[name]
                m.update(eci=num(r.get("eci")), eci_ci_low=num(r.get("eci_ci_low")), eci_ci_high=num(r.get("eci_ci_high")))
                fill(m, None, r.get("Organization"), r.get("Country (of organization)"), r.get("date"), "epoch ECI")
                m["accessibility"] = m["accessibility"] or clean(r.get("Model accessibility"))
    except KeyError:
        pass

    # Base "all AI models" : date de publication / paramètres, par correspondance exacte du nom (casse ignorée)
    t = fetch_text(EPOCH_ALL, "epoch_all_ai_models.csv")
    n_all = 0
    if t:
        idx = {}
        for r in rows_of(t.lstrip("﻿")):
            idx.setdefault(r["Model"].strip().lower(), r)
        for m in models.values():
            r = idx.get(m["name"].lower())
            if not r:
                continue
            n_all += 1
            m["parameters"] = num(r.get("Parameters"))
            m["organisation"] = m["organisation"] or clean(r.get("Organization"))
            m["country"] = m["country"] or clean(r.get("Country (of organization)"))
            m["accessibility"] = m["accessibility"] or clean(r.get("Model accessibility"))
            if not m["release_date"] and clean(r.get("Publication date")):
                m["release_date"], m["release_date_source"] = r["Publication date"][:10], "epoch all_ai_models.csv"
    else:
        print("Epoch : all_ai_models.csv non obtenu")

    rows = sorted(models.values(), key=lambda m: (m["release_date"] or "9999", m["name"]))
    out = {
        "source": "Epoch AI Benchmarking Hub",
        "url": EPOCH_ZIP,
        "urls": [EPOCH_ZIP, EPOCH_ALL, "https://epoch.ai/benchmarks"],
        "fetched": TODAY,
        "licence": "CC BY 4.0 (Epoch AI, 'Capabilities & benchmarking', epoch.ai/benchmarks)",
        "notes": ("Une ligne par modèle (model_group d'Epoch ; à défaut l'identifiant de version ou le libellé MMLU). "
                  "gpqa_diamond = meilleur run parmi toutes les versions/réglages de raisonnement du modèle, "
                  "gpqa_diamond_model_version = identifiant exact du run retenu (suffixe _high/_max/_16K = réglage de raisonnement) ; "
                  "tous les runs sont dans gpqa_diamond_runs. mmlu = meilleure entrée 5-shot (à défaut meilleure entrée), "
                  "valeurs rapportées par des sources externes (papiers, Stanford HELM) et non mesurées par Epoch ; détail dans mmlu_entries. "
                  f"parameters/date complétés depuis all_ai_models.csv par nom exact ({n_all} correspondances)."),
        "scale": {
            "gpqa_diamond": "percent 0-100 (accuracy, hasard = 25) ; converti depuis 0-1 ; runs Epoch (Inspect)",
            "gpqa_diamond_stderr": "points de pourcentage",
            "mmlu": "percent 0-100 (exact match) ; converti depuis 0-1 ; voir mmlu_shots",
            "eci": "Epoch Capabilities Index, échelle propre à Epoch (non bornée)",
            "parameters": "nombre de paramètres (unités)",
        },
        "rows": rows,
    }
    dump(out, RAW / "ext_epoch.json")
    return out


# ---------------------------------------------------------------- 2. LMArena
ARENA_PARQUET = "https://huggingface.co/datasets/lmarena-ai/leaderboard-dataset/resolve/main/text/full-00000-of-00001.parquet"
ARENA_TREE = "https://huggingface.co/api/spaces/lmarena-ai/arena-leaderboard/tree/main"
ARENA_FILE = "https://huggingface.co/spaces/lmarena-ai/arena-leaderboard/resolve/main/"


def arena_tables():
    """MMLU / MT-bench / cutoff / lien depuis les anciens leaderboard_table_YYYYMMDD.csv (2023-2025)."""
    tree = fetch_text(ARENA_TREE, "arena_space_tree.json")
    if not tree:
        print("LMArena : liste des fichiers du space non obtenue")
        return {}, [], []
    files = sorted(x["path"] for x in json.loads(tree) if re.fullmatch(r"leaderboard_table_\d{8}\.csv", x["path"]))
    parsed = []
    for f in files:
        t = fetch_text(ARENA_FILE + f, "arena_" + f)
        if not t:
            continue
        d = f[18:26]
        parsed.append((f"{d[:4]}-{d[4:6]}-{d[6:]}", rows_of(t.lstrip("﻿"))))
    name2key = {}
    for _, rs in parsed:
        for r in rs:
            if r.get("key") and r.get("Model"):
                name2key[r["Model"].strip().lower()] = r["key"].strip()
    info = {}
    for date, rs in parsed:  # chronologique : la valeur la plus récente non vide l'emporte
        for r in rs:
            model = (r.get("Model") or "").strip()
            if not model:
                continue
            key = (r.get("key") or "").strip() or name2key.get(model.lower())
            e = info.setdefault(key or ("name:" + model), {"key": key, "table_name": model, "table_first_date": date})
            e["table_name"], e["table_last_date"] = model, date
            for field, col, conv in (("mmlu", "MMLU", pct), ("mt_bench", "MT-bench (score)", num),
                                     ("knowledge_cutoff", "Knowledge cutoff date", clean),
                                     ("licence", "License", clean), ("organisation", "Organization", clean),
                                     ("link", "Link", clean), ("table_elo", "Arena Elo rating", num)):
                v = conv(r.get(col))
                if v is not None and v != "-":
                    e[field] = v
                    if field == "table_elo":
                        e["table_elo_date"] = date
    return info, files, [d for d, _ in parsed]


def build_lmarena():
    import pandas as pd

    raw = fetch_bin(ARENA_PARQUET, EXT / "arena_text_full.parquet")
    if not raw:
        print("LMArena : parquet non obtenu")
        return None
    df = pd.read_parquet(io.BytesIO(raw))
    df = df[df.category == "overall"].sort_values(["leaderboard_publish_date", "rank"])
    df = df.drop_duplicates(["model_name", "leaderboard_publish_date"])
    dates = sorted(df.leaderboard_publish_date.unique())
    newest = dates[-1]

    hist = {}
    for name, g in df.groupby("model_name", sort=False):
        f, l = g.iloc[0], g.iloc[-1]
        peak = g.loc[g.rating.idxmax()]
        orgs = [o for o in g.organization if isinstance(o, str) and o.strip()]
        lics = [o for o in g.license if isinstance(o, str) and o.strip()]
        hist[name] = {
            "name": name, "aliases": [], "organisation": orgs[-1] if orgs else None,
            "licence": lics[-1] if lics else None,
            "elo_last": num(round(float(l.rating), 2)), "elo_last_date": l.leaderboard_publish_date,
            "elo_last_ci_low": num(l.rating_lower), "elo_last_ci_high": num(l.rating_upper),
            "votes_last": num(l.vote_count), "rank_last": num(l["rank"]),
            "first_date": f.leaderboard_publish_date, "elo_first": num(round(float(f.rating), 2)),
            "elo_peak": num(round(float(peak.rating), 2)), "elo_peak_date": peak.leaderboard_publish_date,
            "n_snapshots": int(len(g)), "listed_in_newest_snapshot": l.leaderboard_publish_date == newest,
            "mmlu": None, "mt_bench": None, "knowledge_cutoff": None, "link": None,
        }
        for k in ("elo_last_ci_low", "elo_last_ci_high"):
            if hist[name][k] is not None:
                hist[name][k] = round(hist[name][k], 2)
        for k in ("votes_last", "rank_last"):
            if hist[name][k] is not None:
                hist[name][k] = int(hist[name][k])

    # Renommage d'octobre 2026 : identifiants API (claude-3-opus-20240229) -> noms d'affichage
    # (Claude 3 Opus (20240229)). On fusionne quand les jetons alphanumériques sont identiques
    # et que le nouveau nom apparaît au moment où l'ancien disparaît.
    by_tok = defaultdict(list)
    for n in hist:
        by_tok[toks(n)].append(n)
    merged = 0
    for group in by_tok.values():
        if len(group) != 2:
            continue
        old, new = sorted(group, key=lambda n: hist[n]["first_date"])
        o, n = hist[old], hist[new]
        if o["elo_last_date"] > n["first_date"] or n["elo_last_date"] <= o["elo_last_date"]:
            continue  # les deux noms coexistent : modèles distincts
        n.update(first_date=o["first_date"], elo_first=o["elo_first"], n_snapshots=o["n_snapshots"] + n["n_snapshots"])
        if o["elo_peak"] > n["elo_peak"]:
            n.update(elo_peak=o["elo_peak"], elo_peak_date=o["elo_peak_date"])
        n["aliases"] = [old] + o["aliases"]
        n["organisation"] = n["organisation"] or o["organisation"]
        n["licence"] = n["licence"] or o["licence"]
        n["alias_match"] = "tokens"
        del hist[old]
        merged += 1

    def absorb(old, new, how):
        o, n = hist[old], hist[new]
        n.update(first_date=o["first_date"], elo_first=o["elo_first"], n_snapshots=o["n_snapshots"] + n["n_snapshots"])
        if o["elo_peak"] > n["elo_peak"]:
            n.update(elo_peak=o["elo_peak"], elo_peak_date=o["elo_peak_date"])
        n["aliases"] = [old] + o["aliases"]
        n["alias_match"] = how
        del hist[old]

    # Reliquat du renommage (noms trop différents, ex. command-r-plus -> Command R+) : même organisation,
    # ancien nom disparu au dernier snapshot "identifiants", nouveau nom apparu au premier snapshot
    # "noms d'affichage", score quasi identique (<= 2 points) et appariement mutuel unique.
    switch = next((d for d in dates if sum(1 for h in hist.values()
                                           if h["first_date"] == d and not h["aliases"]) >= 20 and d > "2026"), None)
    merged2 = 0
    if switch:
        prev = [d for d in dates if d < switch][-3:]
        olds = [n for n, h in hist.items() if h["elo_last_date"] in prev and not h["aliases"]]
        news = [n for n, h in hist.items() if h["first_date"] == switch and not h["aliases"]]
        org = lambda n: (hist[n]["organisation"] or "").lower()
        first_new = {n: float(df[(df.model_name == n) & (df.leaderboard_publish_date == switch)].rating.iloc[0]) for n in news}
        cand = lambda a, pool, val: sorted((abs(val(a, b)), b) for b in pool if org(a) == org(b))
        dist = lambda o, n: hist[o]["elo_last"] - first_new[n]
        live = lambda pool: [x for x in pool if x in hist]
        for o in list(olds):
            olds, news = live(olds), live(news)
            c = cand(o, news, dist)
            if not c or c[0][0] > 2 or (len(c) > 1 and c[1][0] <= 2):
                continue
            n = c[0][1]
            back = cand(n, olds, lambda nn, oo: dist(oo, nn))
            if back[0][1] != o or (len(back) > 1 and back[1][0] <= 2):
                continue
            absorb(o, n, "organisation+score")
            news = [x for x in news if x != n]
            merged2 += 1

    # Jointure des anciens tableaux (MMLU, MT-bench) sur la clé d'origine
    info, files, table_dates = arena_tables()
    lookup = {}
    for r in hist.values():
        for a in [r["name"]] + r["aliases"]:
            lookup[a.lower()] = r
    extra = []
    for e in info.values():
        r = lookup.get((e.get("key") or "").lower()) or lookup.get(e["table_name"].lower())
        if r is None:
            if e.get("mmlu") is None and e.get("mt_bench") is None and e.get("table_elo") is None:
                continue
            # modèle présent seulement dans les anciens tableaux (pas dans l'historique des scores)
            extra.append({
                "name": e["table_name"], "aliases": [e["key"]] if e.get("key") else [],
                "organisation": e.get("organisation"), "licence": e.get("licence"),
                "elo_last": e.get("table_elo"), "elo_last_date": e.get("table_elo_date"),
                "elo_last_ci_low": None, "elo_last_ci_high": None, "votes_last": None, "rank_last": None,
                "first_date": e["table_first_date"] if e.get("table_elo") is not None else None,
                "elo_first": None, "elo_peak": None, "elo_peak_date": None, "n_snapshots": 0,
                "listed_in_newest_snapshot": False, "mmlu": e.get("mmlu"), "mt_bench": e.get("mt_bench"),
                "knowledge_cutoff": e.get("knowledge_cutoff"), "link": e.get("link"),
                "only_in_leaderboard_table_csv": True,
            })
            continue
        for k in ("mmlu", "mt_bench", "knowledge_cutoff", "link"):
            r[k] = e.get(k)
        r["organisation"] = r["organisation"] or e.get("organisation")
        r["licence"] = r["licence"] or e.get("licence")
        if e["table_name"] not in [r["name"]] + r["aliases"]:
            r["aliases"].append(e["table_name"])

    rows = sorted(hist.values(), key=lambda r: (r["first_date"], r["name"])) + sorted(extra, key=lambda r: r["name"])
    out = {
        "source": "LMArena (ex-LMSYS Chatbot Arena) — text leaderboard, catégorie overall",
        "url": ARENA_PARQUET,
        "urls": [ARENA_PARQUET, ARENA_TREE, ARENA_FILE + "leaderboard_table_YYYYMMDD.csv"],
        "fetched": TODAY,
        "snapshots": {"count": len(dates), "first": dates[0], "last": newest,
                      "leaderboard_table_csv": {"count": len(table_dates),
                                                "first": table_dates[0] if table_dates else None,
                                                "last": table_dates[-1] if table_dates else None}},
        "notes": ("Une ligne par modèle. Scores : dataset HF lmarena-ai/leaderboard-dataset, config 'text', split 'full', "
                  "catégorie 'overall'. elo_last/elo_last_date = dernière apparition ; first_date/elo_first = première. "
                  f"En octobre 2026 le dataset est passé des identifiants API aux noms d'affichage : {merged} paires fusionnées "
                  f"automatiquement (jetons alphanumériques identiques, sans chevauchement de dates ; alias_match='tokens') et {merged2} "
                  "par organisation identique + score quasi identique (<= 2 points) à la bascule (alias_match='organisation+score', "
                  "appariement heuristique à vérifier si critique) ; l'ancien identifiant est dans aliases. "
                  "Les modèles dont le renommage n'a pas pu être apparié restent sur deux lignes (l'ancienne s'arrête mi-octobre 2026). "
                  "mmlu / mt_bench / knowledge_cutoff / link viennent des anciens leaderboard_table_*.csv du space "
                  "lmarena-ai/arena-leaderboard (2023-06 -> 2025-08), valeur la plus récente non vide ; lignes "
                  "only_in_leaderboard_table_csv = modèles listés dans ces CSV sans historique de score. "
                  "COMPARABILITÉ : l'échelle change dans le temps — Elo en ligne jusqu'au 2024-01-09 puis Bradley-Terry ; "
                  "style control par défaut et recalage de l'offset le 2025-05-16 ; repondération par fréquence le 2025-07-23. "
                  "Un score figé d'un modèle retiré n'est donc pas strictement comparable à un score récent ; "
                  "les scores 2023 (elo_first des premiers modèles) sont sur l'ancienne échelle Elo."),
        "scale": {
            "elo_last / elo_first / elo_peak": "Arena score (Elo puis Bradley-Terry), ~800-1550, sans unité, relatif au pool de modèles",
            "elo_last_ci_low / elo_last_ci_high": "bornes de l'intervalle de confiance publié (absentes en 2023)",
            "mmlu": "percent 0-100 ; converti depuis 0-1 ; valeurs rapportées par LMSYS (5-shot), figées vers 2023-2024",
            "mt_bench": "score 1-10 (juge GPT-4)",
            "knowledge_cutoff": "texte tel que publié (AAAA/M)",
        },
        "rows": rows,
    }
    dump(out, RAW / "ext_lmarena.json")
    return out


# ---------------------------------------------------------------- 3. LifeArchitect
LA_PAGE = "https://lifearchitect.ai/models-table/"
LA_SHEET = "1kc262HZSMAWI6FVsh0zJwbB-ooYvzhCHaHcNUiA0_hY"
LA_GIDS = ["1158069878", "792605845"]
LA_EXPORT = "https://docs.google.com/spreadsheets/d/{id}/export?format=csv&gid={gid}"
LA_FEED = "https://models-table-data.adt-360.workers.dev/"
MONTHS = {m: i + 1 for i, m in enumerate("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split())}
LA_COLS = [("model", "name", "s"), ("lab", "lab", "s"), ("playground", "playground", "s"),
           ("parameters (b)", "parameters_b", "n"), ("params (total, b)", "parameters_b", "n"),
           ("params (active, b)", "parameters_active_b", "n"),
           ("tokens trained (b)", "tokens_trained_b", "n"), ("ratio tokens:params", "ratio_tokens_params", "s"),
           ("data ratio", "ratio_tokens_params", "s"), ("alscore", "alscore", "n"),
           ("mmlu -pro", "mmlu_pro", "n"), ("mmlu", "mmlu", "n"), ("gpqa", "gpqa", "n"), ("hle", "hle", "n"),
           ("training dataset", "training_dataset", "s"), ("announced", "announced_raw", "s"),
           ("public?", "public_raw", "s"), ("paper", "paper", "s"), ("arch", "arch", "s"), ("tags", "tags", "s"),
           ("notes", "notes", "s"), ("count", "count", "s"), ("country", "country", "s"),
           ("disclosure", "disclosure_score", "n"), ("estimated total", "estimated_total_params", "s")]
PUBLIC = {"🟢": "public", "🟡": "limited", "🔴": "not public"}


def la_parse(text: str):
    arr = list(csv.reader(io.StringIO(text)))
    hi = next((i for i, r in enumerate(arr[:8]) if r and r[0].strip().lower() == "model"), None)
    if hi is None:
        return [], []
    hdr = [re.sub(r"\s+", " ", h).strip() for h in arr[hi]]
    cols = {}
    for i, h in enumerate(hdr):
        hl = h.lower().replace("🔒", "")
        for prefix, field, kind in LA_COLS:
            if hl.startswith(prefix) and field not in [c[0] for c in cols.values()]:
                cols[i] = (field, kind)
                break
    rows = []
    for r in arr[hi + 1:]:
        name = (r[0] if r else "").strip()
        if name.lower().startswith("about this sheet"):
            break
        if not name or name.lower().startswith(("this sheet has been moved", "moved to")):
            continue
        o = {}
        for i, (field, kind) in cols.items():
            v = r[i].strip() if i < len(r) else ""
            if kind == "n":
                o[field] = num(v)
                if v and o[field] is None:
                    o[field + "_raw"] = v
            else:
                o[field] = v or None
        a = o.get("announced_raw") or ""
        m = re.fullmatch(r"([A-Z][a-z]{2})/(\d{4})", a)
        o["announced"] = f"{m.group(2)}-{MONTHS[m.group(1)]:02d}" if m and m.group(1) in MONTHS else None
        o["public"] = PUBLIC.get(o.get("public_raw") or "")
        rows.append(o)
    return rows, hdr


def build_lifearchitect():
    best, tried = None, []
    for gid in LA_GIDS:
        url = LA_EXPORT.format(id=LA_SHEET, gid=gid)
        raw = fetch_bin(url, EXT / f"lifearchitect_sheet_{gid}.csv")
        if not raw:
            tried.append(f"{url} -> non obtenu")
            continue
        text = raw.decode("utf-8", "replace")
        if re.match(r"\s*<(!doctype|html)", text, re.I):
            tried.append(f"{url} -> HTML (onglet non public)")
            (EXT / f"lifearchitect_sheet_{gid}.csv").unlink(missing_ok=True)
            continue
        rows, hdr = la_parse(text)
        tried.append(f"{url} -> {len(rows)} lignes")
        if rows and (best is None or len(rows) > len(best[1])):
            best = (url, rows, hdr)
    # flux public actuel de la page (Cloudflare Worker) : tenté tel quel, sans contourner un refus
    feed_status = None
    try:
        r = common._session.get(LA_FEED, timeout=60)
        feed_status = r.status_code
        if r.status_code == 200 and not re.match(r"\s*<(!doctype|html)", r.text, re.I):
            (EXT / "lifearchitect_feed.csv").write_text(r.text, encoding="utf-8")
            rows, hdr = la_parse(r.text)
            tried.append(f"{LA_FEED} -> {len(rows)} lignes")
            if rows and (best is None or len(rows) >= len(best[1])):
                best = (LA_FEED, rows, hdr)
        else:
            tried.append(f"{LA_FEED} -> HTTP {r.status_code} (non utilisé)")
    except requests.RequestException as e:
        tried.append(f"{LA_FEED} -> erreur {type(e).__name__}")
    if not best:
        print("LifeArchitect : non obtenu", tried)
        return None
    url, rows, hdr = best
    ann = sorted(r["announced"] for r in rows if r["announced"])
    out = {
        "source": "LifeArchitect.ai Models Table (Alan D. Thompson)",
        "url": url,
        "urls": [LA_PAGE, url],
        "attempts": tried,
        "fetched": TODAY,
        "original_headers": hdr,
        "announced_range": [ann[0], ann[-1]] if ann else None,
        "notes": ("Une ligne par modèle, valeurs telles que saisies par l'auteur (compilation manuelle : scores annoncés par les labos, "
                  "paramètres souvent ESTIMÉS par l'auteur pour les modèles fermés). Lignes 'TBA' = modèles annoncés/attendus (announced = null). "
                  "announced = mois ISO AAAA-MM (la source ne donne que Mois/Année), announced_raw = texte d'origine. "
                  "public_raw = pastille d'origine ; public = lecture de la pastille (🟢 public, 🟡 limited, 🔴 not public) — "
                  "indique la disponibilité publique du modèle, PAS une licence open-weights. "
                  "La page actuelle charge ses données depuis un flux Cloudflare Worker "
                  f"({LA_FEED}, HTTP {feed_status} hors navigateur) ; ce fichier provient de l'onglet public du Google Sheet historique, "
                  "qui peut être en retard sur la page (voir announced_range)."),
        "scale": {
            "mmlu": "percent 0-100, tel qu'annoncé (conditions de shots variables)",
            "mmlu_pro": "percent 0-100", "gpqa": "percent 0-100 (variante GPQA non précisée, généralement Diamond pour les modèles récents)",
            "hle": "percent 0-100 (Humanity's Last Exam)",
            "parameters_b": "milliards de paramètres (souvent estimés)", "tokens_trained_b": "milliards de tokens d'entraînement (souvent estimés)",
            "alscore": "sqrt(parameters_b x tokens_trained_b) / 300, indicateur maison de l'auteur",
        },
        "rows": rows,
    }
    dump(out, RAW / "ext_lifearchitect.json")
    return out


# ---------------------------------------------------------------- 4. Open LLM Leaderboard v1
OLLM_TREE = "https://huggingface.co/api/datasets/open-llm-leaderboard-old/contents/tree/main/data"
OLLM_BASE = "https://huggingface.co/datasets/open-llm-leaderboard-old/contents/resolve/main/"
# comptes Hugging Face officiels de labos (les fine-tunes/merges communautaires sont exclus par construction)
OLLM_ORGS = {
    "meta-llama": "Meta", "facebook": "Meta", "mistralai": "Mistral AI", "tiiuae": "TII", "mosaicml": "MosaicML",
    "microsoft": "Microsoft", "google": "Google", "Qwen": "Alibaba", "01-ai": "01.AI", "deepseek-ai": "DeepSeek",
    "stabilityai": "Stability AI", "databricks": "Databricks", "EleutherAI": "EleutherAI", "bigscience": "BigScience",
    "openai-community": "OpenAI", "gpt2": "OpenAI", "internlm": "Shanghai AI Lab", "THUDM": "Zhipu AI / Tsinghua",
    "baichuan-inc": "Baichuan", "CohereForAI": "Cohere", "ai21labs": "AI21 Labs", "nvidia": "NVIDIA",
    "apple": "Apple", "allenai": "Allen AI", "upstage": "Upstage", "HuggingFaceH4": "Hugging Face",
    "HuggingFaceTB": "Hugging Face", "lmsys": "LMSYS", "togethercomputer": "Together", "bigcode": "BigCode",
    "Salesforce": "Salesforce", "codellama": "Meta", "ibm-granite": "IBM", "ibm": "IBM", "xai-org": "xAI",
    "OpenAssistant": "OpenAssistant", "cerebras": "Cerebras", "BAAI": "BAAI", "mistral-community": "Mistral AI",
    "abacusai": None, "RWKV": "RWKV", "openlm-research": "OpenLM", "moonshotai": "Moonshot", "tencent": "Tencent",
    "rinna": None, "LLM360": "LLM360", "h2oai": "H2O.ai", "writer": "Writer", "aisingapore": "AI Singapore",
    "speakleash": None, "OpenBuddy": None,
}
OLLM_ORGS = {k: v for k, v in OLLM_ORGS.items() if v}


def build_openllm():
    import pandas as pd

    tree = fetch_text(OLLM_TREE, "openllm_old_tree.json")
    if not tree:
        print("Open LLM Leaderboard : non obtenu")
        return None
    paths = [x["path"] for x in json.loads(tree) if x["path"].endswith(".parquet")]
    if not paths:
        return None
    url = OLLM_BASE + paths[0]
    raw = fetch_bin(url, EXT / "openllm_old_contents.parquet")
    if not raw:
        print("Open LLM Leaderboard : parquet non obtenu")
        return None
    df = pd.read_parquet(io.BytesIO(raw))
    df["org"] = df.fullname.str.split("/").str[0]
    df = df[df.org.isin(OLLM_ORGS) & df.MMLU.notna()]
    df = df[df["Weight type"] == "Original"]
    pref = {"bfloat16": 0, "float16": 0, "8bit": 1, "4bit": 2, "GPTQ": 3}
    rows = []
    bench = ["ARC", "HellaSwag", "MMLU", "TruthfulQA", "Winogrande", "GSM8K"]
    for full, g in df.groupby("fullname"):
        g = g.assign(_p=g.Precision.map(pref).fillna(9)).sort_values(["_p", "MMLU"], ascending=[True, False])
        b = g.iloc[0]
        o = {"name": full, "organisation": OLLM_ORGS[b.org], "hf_org": b.org,
             "type": clean(b.Type), "architecture": clean(b.Architecture), "precision": clean(b.Precision),
             "hub_licence": clean(b["Hub License"]), "params_b": num(b["#Params (B)"]) or None,
             "eval_date": clean(str(b.date)[:10]) if b.date else None}
        o["mmlu"] = round(float(b.MMLU), 2)
        for c in bench:
            if c != "MMLU":
                o[c.lower()] = None if pd.isna(b[c]) else round(float(b[c]), 2)
        o["average"] = None if pd.isna(b["Average ⬆️"]) else round(float(b["Average ⬆️"]), 2)
        o["variants"] = [{"precision": r.Precision, "mmlu": round(float(r.MMLU), 2)} for r in g.itertuples()]
        rows.append(o)
    rows.sort(key=lambda r: (r["organisation"], r["name"]))
    ed = sorted(r["eval_date"] for r in rows if r["eval_date"])
    out = {
        "source": "Hugging Face Open LLM Leaderboard v1 (archive open-llm-leaderboard-old/contents)",
        "url": url, "urls": [OLLM_TREE, url], "fetched": TODAY,
        "eval_date_range": [ed[0], ed[-1]] if ed else None,
        "notes": ("Une ligne par dépôt Hugging Face, limité aux comptes officiels de labos (liste OLLM_ORGS du script) ; "
                  "fine-tunes et merges communautaires exclus. Inclut modèles de base ET variantes instruct/chat officielles (voir type). "
                  "Si plusieurs précisions ont été évaluées : float16/bfloat16 d'abord, puis meilleur MMLU ; toutes dans variants. "
                  "eval_date = date d'évaluation sur le leaderboard, PAS la date de sortie du modèle. "
                  "params_b arrondi à l'entier par la source (0 -> null). "
                  "MMLU mesuré par le harness (lm-eval, hendrycksTest 5-shot, moyenne des 57 sujets, log-vraisemblance sans chat template) : "
                  "en général inférieur de quelques points aux chiffres annoncés par les labos et non comparable aux MMLU 'API' d'autres sources."),
        "scale": {"mmlu": "percent 0-100 (hendrycksTest 5-shot, accuracy moyenne)",
                  "arc / hellaswag / truthfulqa / winogrande / gsm8k / average": "percent 0-100",
                  "params_b": "milliards de paramètres (arrondi)"},
        "rows": rows,
    }
    dump(out, RAW / "ext_openllm.json")
    return out


# ---------------------------------------------------------------- main
def summary(label, out, fields):
    if not out:
        print(f"{label:<14} NON OBTENU")
        return
    rows = out["rows"]
    filled = ", ".join(f"{f}={sum(1 for r in rows if r.get(f) is not None)}" for f in fields)
    print(f"{label:<14} {len(rows):>5} lignes | {filled}")


if __name__ == "__main__":
    only = [a for a in sys.argv[1:] if not a.startswith("--")]
    jobs = [("epoch", build_epoch, ["release_date", "gpqa_diamond", "mmlu", "eci", "organisation", "parameters"]),
            ("lmarena", build_lmarena, ["elo_last", "first_date", "organisation", "licence", "mmlu", "mt_bench"]),
            ("lifearchitect", build_lifearchitect, ["lab", "parameters_b", "announced", "mmlu", "mmlu_pro", "gpqa", "hle", "public"]),
            ("openllm", build_openllm, ["mmlu", "params_b", "eval_date"])]
    for label, fn, fields in jobs:
        if only and label not in only:
            continue
        try:
            summary(label, fn(), fields)
        except Exception as e:  # une source en échec ne bloque pas les autres
            print(f"{label:<14} ERREUR {type(e).__name__}: {e}")
