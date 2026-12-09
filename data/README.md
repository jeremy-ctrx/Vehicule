# 🗄️ Base de connaissances SQLite — cahier d'entretien

`cahier-entretien.db` est une base **SQLite générée automatiquement** à partir des fichiers Markdown de [`cahier-entretien/`](../cahier-entretien/README.md) : fiches modèles, guides (tarifs, achat d'occasion) et sélection d'annonces.

> ⚠️ **Les Markdown restent la source de vérité.** Ne pas modifier la base à la main : modifier la fiche, puis régénérer.
> Les prix sont des **ordres de grandeur** (fourchettes indicatives, marché français), jamais des devis.

## Régénérer

```bash
python3 tools/build_kb.py            # reconstruit data/cahier-entretien.db (remplacement atomique)
python3 tools/build_kb.py --dry-run  # parse + contrôles, sans écrire
python3 tools/build_kb.py --strict   # code retour 2 si une fiche est mal formée
python3 -m unittest tools/test_build_kb.py -v   # tests
```

Aucune dépendance : Python 3.9+ standard (module `sqlite3` avec FTS5).

## Interroger

- Outil fourni (lecture seule, pas besoin du client `sqlite3`) :
  ```bash
  python3 tools/kb_query.py --fiche yaris                     # résumé complet d'un modèle
  python3 tools/kb_query.py --fts "courroie humide"           # recherche plein texte (sans accents)
  python3 tools/kb_query.py "SELECT * FROM v_annonces"        # SQL libre
  python3 tools/kb_query.py --file tools/requetes-exemples.sql
  ```
- Ou tout client SQLite : DB Browser for SQLite, DBeaver, `sqlite3`, Excel/Power BI via ODBC, Python/pandas.

## Schéma

| Table | Contenu | Source |
|---|---|---|
| `marques` | Marques | dossier / index |
| `modeles` | Modèle, catégorie, fiche, avertissement, base d'entretien, cible d'achat | en-tête, §3, §7, index README |
| `generations` | Générations, années début/fin | §1 |
| `motorisations` | Moteur, code, énergie, années, **type de distribution** normalisé, remplacement, prix min/max | §2 |
| `plan_entretien` | Échéances (années / km extraits), opérations, prix | §3 |
| `specificites` | Points par moteur / boîte | §4 |
| `points_faibles` | Problème, moteurs concernés, symptôme, coût min/max | §5 |
| `budgets_annuels` | Budget annuel par profil | §6 |
| `remises_a_niveau` | Budget de remise à niveau à l'achat | §7 |
| `notes_achat` | Factures à exiger, échéances 50-130 000 km… | §7 |
| `recommandations` | `privilegier` / `eviter` | §7 |
| `annonces` | Annonces analysées (prix, prix réel, score ★, verdict, détail) | selection-occasions-reunion.md |
| `tarifs` | Taux horaires et opérations courantes | guide-tarifs.md |
| `bareme_negociation` | Décotes à négocier (€ ou %) | guide-achat-occasion.md §5 |
| `configurations_a_fuir` | Configurations à fuir | guide-achat-occasion.md §6 |
| `sections` + `sections_fts` | Texte intégral de chaque section, index **FTS5** insensible aux accents | tous les Markdown |
| `meta` | Version de schéma, date de génération, commit source | — |

**Vues** : `v_modeles`, `v_motorisations`, `v_plan_entretien`, `v_points_faibles`, `v_budgets`, `v_annonces` (jointures marque/modèle déjà faites).

**Conventions** :
- Chaque valeur chiffrée conserve son texte d'origine (`*_txt`) ; `*_min` / `*_max` sont extraits automatiquement (NULL si non chiffré : « variable », « mise à jour »… ; 0 si « gratuit »).
- `type_distribution` ∈ `chaine`, `courroie`, `courroie_humide`, `mixte` (ligne regroupant plusieurs moteurs), `sans` (électrique), NULL (non renseigné).
- `annee_fin` NULL = toujours produit.
