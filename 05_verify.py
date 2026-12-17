"""Vérification headless : erreurs console, frontière recalculée indépendamment, captures des préréglages.

Usage : python 05_verify.py [chemin_html]      Captures : shots/<préréglage>.png
"""
import json, pathlib, sys
from playwright.sync_api import sync_playwright
from common import ROOT

HTML = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else pathlib.Path.home() / "Downloads" / "LLM_Pareto_Explorer_v3.html"
SHOTS = ROOT / "shots"
SHOTS.mkdir(exist_ok=True)
PRESETS = ["hist_price", "hist_cost", "hist_time", "params_time", "aa_cost", "aa_ttft", "aa_time", "bl_price", "bl_time", "arena_time", "arena_price", "eci_time", "gpqa_bl", "mmlu_time", "out_time", "providers"]

STATE_JS = """() => {
  const a = window.__app, S = a.state, L = a.last;
  return {x:S.x, y:S.y, xInv:S.xInv, yInv:S.yInv, n:L.rows.length, front:[...L.front],
          rows:L.rows.map(d => ({id:d.id, x:d._x, y:d._y})),
          kpi:[kN.textContent, kP.textContent, kX.textContent],
          legend:(() => { const l = document.querySelector('#chart .legend'), p = document.querySelector('#chart .nsewdrag');
                          if (!l || !p) return null; const a = l.getBoundingClientRect(), b = p.getBoundingClientRect();
                          return {legendLeft:a.left, plotRight:b.right}; })()};
}"""
BEST = {"release": "min", "arena": "max", "aa43": "max", "hle": "max", "mmluPro": "max", "params": "max", "speed": "max", "eci": "max", "aa5": "max", "benchlm": "max", "gpqa": "max", "mmlu": "max", "ctx": "max"}


def brute_front(rows, xd, yd):
    """Référence O(n²) : un point est sur la frontière si aucun autre n'est au moins aussi bon en X et strictement
    meilleur en Y, ni égal en Y et strictement meilleur en X (équivalent au balayage, aux ex æquo près)."""
    bx = (lambda a, b: a >= b) if xd == "max" else (lambda a, b: a <= b)
    sy = (lambda a, b: a > b) if yd == "max" else (lambda a, b: a < b)
    sx = (lambda a, b: a > b) if xd == "max" else (lambda a, b: a < b)
    out = set()
    for p in rows:
        if not any(q is not p and ((bx(q["x"], p["x"]) and sy(q["y"], p["y"])) or (q["y"] == p["y"] and sx(q["x"], p["x"]))) for q in rows):
            out.add((p["x"], p["y"]))
    return out


def main():
    errors, ok = [], True
    with sync_playwright() as pw:
        br = pw.chromium.launch()
        pg = br.new_page(viewport={"width": 1680, "height": 1000})
        pg.on("console", lambda m: errors.append(f"[{m.type}] {m.text}") if m.type in ("error", "warning") and "GPU stall" not in m.text else None)
        pg.on("pageerror", lambda e: errors.append(f"[pageerror] {e}"))
        pg.goto(HTML.as_uri())
        pg.wait_for_selector("#chart .main-svg")
        for p in PRESETS:
            pg.select_option("#preset", p)
            pg.wait_for_timeout(500)
            st = pg.evaluate(STATE_JS)
            xd, yd = BEST.get(st["x"], "min"), BEST.get(st["y"], "min")
            ref = brute_front(st["rows"], xd, yd)
            got = {(r["x"], r["y"]) for r in st["rows"] if r["id"] in set(st["front"])}
            good = got == ref and len(st["front"]) == len(got)
            leg = st["legend"]
            leg_ok = leg is None or leg["legendLeft"] >= leg["plotRight"] - 1
            ok &= good and leg_ok
            print(f"{p:10s} points={st['kpi'][0]:>4s} frontière={st['kpi'][1]:>3s} exclus={st['kpi'][2]:>4s} "
                  f"| frontière {'OK' if good else 'KO ' + str(sorted(got ^ ref)[:4])} | légende hors tracé: {'OK' if leg_ok else 'KO ' + str(leg)}")
            pg.screenshot(path=str(SHOTS / f"{p}.png"))
        # interactions : clic sur une ligne du tableau, onglet, tri, filtres, CSV, reset
        pg.select_option("#preset", "aa_cost")
        pg.click("#tbody tr >> nth=0")
        assert "sur la frontière" in pg.inner_text("#detail"), "badge frontière absent de la fiche"
        pg.click("#tabAll"); pg.click("#thead th >> nth=4")
        pg.fill("#q", "claude"); pg.wait_for_timeout(200)
        n_claude = int(pg.inner_text("#kN"))
        pg.fill("#q", ""); pg.fill("#tAA", "60"); pg.wait_for_timeout(200)
        n_thr = int(pg.inner_text("#kN"))
        pg.click("#dShort .chip >> text=≥ sept. 2026"); pg.check("#pGroup"); pg.select_option("#gran", "endpoint"); pg.wait_for_timeout(300)
        csv = pg.evaluate("() => window.__app.csvText()")
        head = csv.split("\r\n")[0]
        assert head.endswith(";pareto") and head.count(";") > 20, head
        pg.screenshot(path=str(SHOTS / "interactions.png"))
        pg.click("#resetBtn"); pg.wait_for_timeout(300)
        print(f"recherche 'claude' -> {n_claude} points | seuil AA>=60 -> {n_thr} points | CSV {len(csv.splitlines())} lignes | reset -> {pg.inner_text('#kN')} points")
        pg.click("#chart .nsewdrag", position={"x": 300, "y": 200})
        # réglages par défaut demandés
        st = pg.evaluate("() => { const S = window.__app.state; return [S.preset, S.shape, S.gran]; }")
        assert st == ["aa_cost", "linear", "endpoint"], st
        # panneaux et sections masquables
        for b, sel in (("#tgL", "#left .pbody"), ("#tgR", "#right .pbody"), ("#tgT", "#tableCard .tblwrap")):
            pg.click(b); assert not pg.is_visible(sel) and pg.is_visible(b), sel + " encore visible"
        pg.wait_for_timeout(400); pg.screenshot(path=str(SHOTS / "panneaux_masques.png"))
        for b, sel in (("#tgL", "#left .pbody"), ("#tgR", "#right .pbody"), ("#tgT", "#tableCard .tblwrap")):
            pg.click(b); assert pg.is_visible(sel), sel + " pas réaffiché"
        # bouton Open / Closed source
        n = {}
        for v in ("all", "open", "closed"):
            pg.click(f"#licSeg button[data-v={v}]"); pg.wait_for_timeout(150); n[v] = int(pg.inner_text("#kN"))
        assert 0 < n["open"] < n["all"] and 0 < n["closed"] < n["all"], n
        assert pg.evaluate("() => window.__app.last.rows.every(d => d.open === false)"), "closed contient de l'open"
        pg.click("#licSeg button[data-v=all]"); print("licence :", n)
        # prix d'époque : GPT-4o chez OpenRouter valait 5/15 $ en août 2024, 2,5/10 $ ensuite
        pg.select_option("#preset", "out_time"); pg.select_option("#gran", "endpoint"); pg.select_option("#priceMode", "asof")
        for to, want in (("2024-08-31", 15), ("2026-12-01", 10)):
            pg.fill("#dTo", to); pg.wait_for_timeout(200)
            got = pg.evaluate("() => (window.__app.RECS.find(d => d.model === 'GPT-4o' && d.provider === 'OpenRouter') || {}).priceOut")
            assert got == want, (to, got)
        pg.click("#resetBtn"); pg.wait_for_timeout(200)
        pg.click("#right .sec h2 >> text=Créateurs"); assert not pg.is_visible("#fCreator")
        pg.click("#right .sec h2 >> text=Créateurs"); assert pg.is_visible("#fCreator")
        # frise : période, intervalle, animation (cumul puis fenêtre glissante)
        pg.click("#dShort .chip >> text=2026"); pg.wait_for_timeout(200)
        assert pg.input_value("#dFrom") == "2026-01-01", pg.input_value("#dFrom")
        pg.click("#dShort .chip >> nth=0")
        for preset, mode in (("aa_cost", "cum"), ("hist_price", "cum"), ("bl_price", "win")):
            pg.select_option("#preset", preset); pg.select_option("#anMode", mode); pg.select_option("#anSpeed", "200")
            end = pg.input_value("#dTo")
            pg.click("#playBtn"); pg.wait_for_timeout(900)
            mid = pg.evaluate("() => ({playing: !!window.__app.AN.timer, to: dTo.value, n: +kN.textContent, rng: document.getElementById('chart').layout.xaxis.range.slice()})")
            assert mid["playing"] and mid["to"] < end, mid
            pg.screenshot(path=str(SHOTS / f"anim_{preset}_{mode}.png"))
            pg.wait_for_function("() => !window.__app.AN.timer", timeout=90000)
            fin = pg.evaluate("() => ({to: dTo.value, rng: document.getElementById('chart').layout.xaxis.range.slice()})")
            assert fin["to"] == end and fin["rng"] == mid["rng"], (mid, fin)
            pg.click("#anReset")
            print(f"animation {mode:3s} sur {preset}: OK (axes figés, fin = {end}, {mid['n']} points à mi-parcours)")
        pg.click("#resetBtn"); pg.wait_for_timeout(300)
        br.close()
    print("console :", errors or "aucune erreur ni avertissement")
    sys.exit(0 if ok and not errors else 1)


if __name__ == "__main__":
    main()
