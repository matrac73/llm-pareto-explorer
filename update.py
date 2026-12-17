"""Mise à jour complète : relève les sources, AJOUTE les nouveautés à l'historique, vérifie, publie.

Lancé chaque lundi à 9 h par le Planificateur de tâches (voir install_task.ps1). Manuel : python update.py [--no-publish]

Garde-fous : une source en panne n'arrête pas les autres (on garde son dernier relevé) ; rien n'est publié si la
vérification du site échoue ou si le nombre de points baisse de plus de 3 %.
"""
import datetime, json, os, shutil, subprocess, sys
from common import ROOT

PY = sys.executable
LOGS = ROOT / "logs"
LOGS.mkdir(exist_ok=True)
SITE = ROOT / "site"
SITE.mkdir(exist_ok=True)
DAY = datetime.date.today().isoformat()
LOG = open(LOGS / f"{DAY}.log", "a", encoding="utf-8")
ENV = {**os.environ, "PYTHONIOENCODING": "utf-8"}


def say(*a):
    s = " ".join(map(str, a))
    LOG.write(s + "\n")
    LOG.flush()
    print(s)


def run(cmd, cwd=ROOT, timeout=3600):
    say(f"\n$ {' '.join(map(str, cmd))}")
    try:
        r = subprocess.run(cmd, cwd=cwd, env=ENV, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        say("délai dépassé")
        return False, ""
    say((r.stdout or "")[-6000:], (r.stderr or "")[-3000:])
    return r.returncode == 0, r.stdout or ""


def notify(title, text):
    """Notification Windows (sans effet si indisponible)."""
    ps = ("Add-Type -AssemblyName System.Windows.Forms,System.Drawing;$n=New-Object Windows.Forms.NotifyIcon;$n.Icon=[Drawing.SystemIcons]::Information;"
          f"$n.Visible=$true;$n.ShowBalloonTip(10000,'{title}','{text}','Info');Start-Sleep 8;$n.Dispose()")
    try:
        subprocess.run(["powershell", "-NoProfile", "-Command", ps], timeout=30, capture_output=True)
    except (OSError, subprocess.TimeoutExpired):
        pass


def finish(ok, msg):
    say(f"\n=== {'OK' if ok else 'ÉCHEC'} — {msg}")
    (LOGS / "last_status.txt").write_text(f"{datetime.datetime.now():%Y-%m-%d %H:%M} {'OK' if ok else 'ECHEC'} {msg}\n", encoding="utf-8")
    notify("LLM Pareto Explorer", msg.replace("'", " "))
    sys.exit(0 if ok else 1)


def count(name):
    p = ROOT / "history" / f"{name}.jsonl"
    return sum(1 for _ in open(p, encoding="utf-8")) if p.exists() else 0


def main():
    say(f"##### {datetime.datetime.now():%Y-%m-%d %H:%M}")
    data = ROOT / "data.json"
    before = len(json.loads(data.read_text(encoding="utf-8"))["records"]) if data.exists() else 0
    n0 = count("offers")
    down = [s for s in ("01_scrape_aa.py", "02_scrape_benchlm.py", "06_scrape_perf_ext.py", "07_scrape_price_ext.py", "08_history.py")
            if not run([PY, s] + ([] if s.startswith("08") else ["--refresh"]))[0]]
    if not run([PY, "03_build_data.py"])[0]:
        finish(False, "la construction des données a échoué, site inchangé")
    after = len(json.loads(data.read_text(encoding="utf-8"))["records"])
    if after < before * 0.97:
        finish(False, f"{after} points contre {before} la dernière fois, site inchangé")
    out = SITE / "index.html"
    if not run([PY, "04_build_html.py", str(out)])[0] or not run([PY, "05_verify.py", str(out)], timeout=1200)[0]:
        finish(False, "la vérification du site a échoué, rien n'est publié")
    msg = f"Relevé du {DAY} : {after} points ({after - before:+d}), {count('offers') - n0} nouvelles offres"
    if down:
        msg += " ; sources en échec : " + ", ".join(s[3:-3] for s in down)
    if "--no-publish" in sys.argv:
        finish(True, msg + " (non publié)")
    ok_git = run(["git", "add", "-A"])[0]
    if subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=ROOT).returncode:
        ok_git = run(["git", "commit", "-m", msg])[0] and run(["git", "push"])[0]
    ok_v = run([shutil.which("vercel.cmd") or shutil.which("vercel") or "vercel", "deploy", "--prod", "--yes"], cwd=SITE, timeout=900)[0]
    if not (ok_git and ok_v):
        finish(False, msg + f" ; publication incomplète (GitHub {'ok' if ok_git else 'KO'}, Vercel {'ok' if ok_v else 'KO'})")
    finish(True, msg)


if __name__ == "__main__":
    main()
