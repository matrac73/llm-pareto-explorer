"""Magasin d'historique en AJOUT SEUL (dossier history/, JSON Lines triés, versionnés dans git).

- offers.jsonl  : une ligne par offre (source × fournisseur × modèle) avec la suite datée de ses prix.
- scores.jsonl  : une ligne par modèle et par source de score, avec la suite datée de chaque métrique.
- rows_*.jsonl  : dernière version connue de chaque ligne des sources « tableau » (AA, BenchLM, LMArena, Epoch…).

Règle : une observation ne supprime jamais rien. Un prix inchangé ne fait que repousser `last` ; un prix différent
ajoute un point daté ; une offre disparue garde tout son passé (son `last` cesse simplement d'avancer).
Les observations peuvent arriver dans le désordre (rattrapage d'archives) : le résultat est le même.
"""
import json
from common import ROOT

H = ROOT / "history"
H.mkdir(exist_ok=True)


def read(name):
    p = H / f"{name}.jsonl"
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x] if p.exists() else []


def write(name, rows):
    tmp = H / f"{name}.tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n")
    tmp.replace(H / f"{name}.jsonl")   # écriture atomique : une coupure ne corrompt pas l'historique


def add_point(series, date, *vals):
    """Insère [date, *vals] dans une suite de points de changement triée ; ne garde que les vrais changements."""
    vals = list(vals)
    prev = [p for p in series if p[0] <= date]
    if prev and prev[-1][1:] == vals:
        return False
    if prev and prev[-1][0] == date:        # deux valeurs le même jour : la première vue fait foi
        return False
    nxt = [p for p in series if p[0] > date]
    if nxt and nxt[0][1:] == vals:          # même valeur vue plus tôt : on avance la date du point
        nxt[0][0] = date
    else:
        nxt.insert(0, [date] + vals)
    series[:] = prev + nxt
    return True


class Offers:
    def __init__(self):
        self.d = {(r["src"], r["prov"], r["id"]): r for r in read("offers")}
        self.n0, self.changes = len(self.d), 0

    def see(self, src, prov, id_, date, pin, pout, **meta):
        if pin is None or pout is None or pin < 0 or pout < 0 or (pin == 0 and pout == 0):
            return
        k = (src, prov, id_)
        r = self.d.get(k)
        new = r is None
        if new:
            r = self.d[k] = {"src": src, "prov": prov, "id": id_, "first": date, "last": date, "p": []}
        if add_point(r["p"], date, float(f"{pin:.4g}"), float(f"{pout:.4g}")) and not new:
            self.changes += 1
        newest = date >= r["last"]
        r["first"], r["last"] = min(r["first"], date), max(r["last"], date)
        for m, v in meta.items():
            if v is not None and (newest or r.get(m) is None):
                r[m] = v

    def save(self):
        write("offers", [self.d[k] for k in sorted(self.d)])
        return len(self.d) - self.n0, self.changes


class Scores:
    def __init__(self):
        self.d = {(r["src"], r["id"]): r for r in read("scores")}
        self.n0 = len(self.d)

    def see(self, src, id_, date, metrics, **meta):
        metrics = {k: v for k, v in metrics.items() if v is not None}
        r = self.d.setdefault((src, id_), {"src": src, "id": id_, "first": date, "last": date, "m": {}})
        for m, v in metrics.items():
            add_point(r["m"].setdefault(m, []), date, *(v if isinstance(v, list) else [round(float(v), 4)]))
        newest = date >= r["last"]
        r["first"], r["last"] = min(r["first"], date), max(r["last"], date)
        for m, v in meta.items():
            if v is not None and (newest or r.get(m) is None):
                r[m] = v

    def save(self):
        write("scores", [self.d[k] for k in sorted(self.d)])
        return len(self.d) - self.n0


def keep_rows(name, rows, key, date):
    """Fusionne les lignes du jour avec celles déjà connues : mise à jour, ajout, jamais de suppression.

    Renvoie toutes les lignes ; `_last` = dernière date où la ligne figurait dans la source.
    Un champ devenu vide garde sa dernière valeur connue."""
    old = {r["_k"]: r for r in read("rows_" + name)}
    n0 = len(old)
    for r in rows:
        k = str(key(r))
        o = old.get(k, {})
        m = {**o, **{f: v for f, v in r.items() if v is not None or f not in o}}
        m["_k"], m["_first"], m["_last"] = k, min(o.get("_first", date), date), max(o.get("_last", date), date)
        old[k] = m
    out = [old[k] for k in sorted(old)]
    write("rows_" + name, out)
    if n0:
        print(f"  {name} : {len(rows)} lignes lues, {len(out) - n0} nouvelles, {len(out)} conservées")
    return out
