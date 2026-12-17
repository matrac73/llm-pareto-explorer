"""Utilitaires partagés : téléchargement avec cache, décodage des payloads Next.js."""
import json, pathlib, re, time, unicodedata
import requests

ROOT = pathlib.Path(__file__).parent
RAW = ROOT / "raw"
RAW.mkdir(exist_ok=True)
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/131.0 Safari/537.36")
_session = requests.Session()
_session.headers.update({"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"})


def fetch(url: str, cache: pathlib.Path, refresh: bool = False, pause: float = 0.25) -> str | None:
    """GET avec cache disque. Retourne None si la page n'existe pas (404) ; le 404 est mis en cache (fichier vide)."""
    cache.parent.mkdir(parents=True, exist_ok=True)
    if cache.exists() and not refresh:
        t = cache.read_text(encoding="utf-8", errors="replace")
        return t or None
    for attempt in range(4):
        try:
            r = _session.get(url, timeout=60)
        except requests.RequestException:
            time.sleep(2 * (attempt + 1))
            continue
        if r.status_code == 200:
            r.encoding = "utf-8"
            cache.write_text(r.text, encoding="utf-8")
            time.sleep(pause)
            return r.text
        if r.status_code == 404:
            cache.write_text("", encoding="utf-8")
            return None
        time.sleep(3 * (attempt + 1))  # 429 / 5xx : on réessaie
    return None


def flight_text(html: str) -> str:
    """Concatène les chunks RSC `self.__next_f.push([1,"..."])` (App Router Next.js)."""
    out = []
    for m in re.finditer(r'self\.__next_f\.push\(\[1,("(?:[^"\\]|\\.)*")\]\)', html):
        try:
            out.append(json.loads(m.group(1)))
        except ValueError:
            pass
    return "".join(out)


def json_after(text: str, key: str):
    """Décode la valeur JSON qui suit `"key":` (première occurrence dont la valeur est un tableau ou un objet)."""
    dec = json.JSONDecoder()
    for m in re.finditer(rf'"{re.escape(key)}":(?=[\[{{])', text):
        try:
            return dec.raw_decode(text[m.end():])[0]
        except ValueError:
            continue
    return None


def next_data(html: str):
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
    return json.loads(m.group(1)) if m else None


def slugify(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def norm_name(s: str) -> str:
    """Clé de rapprochement entre sources : minuscules, sans ponctuation ni mots de statut."""
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"\b(preview|experimental|exp|latest)\b", " ", s)
    return re.sub(r"[^a-z0-9]+", "", s)


def dump(obj, path: pathlib.Path):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")
