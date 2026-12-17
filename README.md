# LLM Pareto Explorer

Explorer interactif de l'histoire des LLM (2018 → aujourd'hui) : performances, prix, latence, par modèle **et par fournisseur**, avec leur frontière de Pareto animée dans le temps.

**Site : https://llm-pareto-explorer.vercel.app**

## Ce qu'il y a dedans

- Environ 8 400 points : modèles × fournisseurs × niveau d'effort, chez plus de 300 fournisseurs et labos.
- Un historique daté des prix de chaque offre, depuis 2023 pour les catalogues.
- Plusieurs échelles de performance : Artificial Analysis v5 et v4.3, LMArena, BenchLM, Epoch ECI, GPQA, MMLU, MMLU-Pro, HLE.

## Sources

| Source | Apport | Profondeur |
|---|---|---|
| [Artificial Analysis](https://artificialanalysis.ai) | index, coût et temps par tâche, latence, prix par hébergeur | relevés mensuels depuis mars 2024 (Wayback Machine) |
| [Azure Retail Prices API](https://learn.microsoft.com/rest/api/cost-management/retail-prices/azure-retail-prices) | tarifs officiels Azure | tarifs datés par Microsoft |
| [AWS Price List, Bedrock](https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/price-changes.html) | tarifs officiels Bedrock | toutes les versions depuis septembre 2023 |
| [models.dev](https://models.dev) | catalogues des fournisseurs, dates de sortie | depuis juin 2025 |
| [LiteLLM](https://github.com/BerriAI/litellm) | catalogues des fournisseurs | depuis septembre 2023 |
| [OpenRouter](https://openrouter.ai) | catalogue et hébergeurs | depuis juillet 2023 |
| [Epoch AI](https://epoch.ai), [LMArena](https://lmarena.ai), [BenchLM](https://benchlm.ai), [LifeArchitect](https://lifearchitect.ai/models-table/), Open LLM Leaderboard | scores, dates, paramètres | 2018 → aujourd'hui |
| Recherche web (`raw/archives_*.json`) | prix de lancement, MMLU, GPQA, avec l'URL de chaque valeur | 2018 → 2026 |

Une valeur introuvable reste vide. La fiche de chaque point indique la provenance de ses valeurs.

## Fonctionnement

```
01, 02, 06, 07   relevé des sources « tableau »          → raw/
08_history.py    relevé des catalogues de prix           → history/offers.jsonl, scores.jsonl
03_build_data.py rapprochement et fusion                 → data.json
04_build_html.py page autonome                           → site/index.html
05_verify.py     tests dans un navigateur sans affichage
update.py        enchaîne le tout, puis publie (chaque lundi à 9 h)
```

`history/` est en **ajout seul** : un prix qui change ajoute un point daté, un modèle retiré garde son passé.

```powershell
python -m venv .venv; .\.venv\Scripts\pip install -r requirements.txt; .\.venv\Scripts\playwright install chromium
.\.venv\Scripts\python update.py --no-publish      # mise à jour sans publication
.\install_task.ps1                                 # tâche planifiée du lundi 9 h
```

## Limites

- La date d'un changement de prix est celle du premier relevé qui le montre, parfois un à deux mois après le changement réel.
- AA v4.3 et AA v5 sont deux échelles différentes ; les valeurs v4.3 des anciens modèles sont en partie estimées par Artificial Analysis.
- MMLU et GPQA mélangent valeurs d'éditeur et mesures indépendantes.
- Certains modèles restent en double quand les sources les nomment trop différemment.

Le code est sous licence MIT. Les données appartiennent à leurs sources respectives et restent soumises à leurs conditions.
