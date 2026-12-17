"""Assemble le fichier HTML autonome : template.html + plotly.min.js + data.json, tout en ligne (hors ligne).

Usage : python 04_build_html.py [chemin_de_sortie]
"""
import json, pathlib, sys
import plotly
from common import ROOT

OUT = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else pathlib.Path.home() / "Downloads" / "LLM_Pareto_Explorer_v3.html"


def main():
    tpl = (ROOT / "template.html").read_text(encoding="utf-8")
    js = (pathlib.Path(plotly.__file__).parent / "package_data" / "plotly.min.js").read_text(encoding="utf-8")
    data = json.loads((ROOT / "data.json").read_text(encoding="utf-8"))
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    assert "/*__PLOTLY__*/" in tpl and "/*__DATA__*/" in tpl
    html = tpl.replace("/*__PLOTLY__*/", js.replace("</script", "<\\/script"), 1).replace("/*__DATA__*/", payload, 1)
    OUT.write_text(html, encoding="utf-8")
    print(f"{OUT} : {OUT.stat().st_size / 1e6:.2f} Mo | plotly.py {plotly.__version__} | {len(data['records'])} records")


if __name__ == "__main__":
    main()
