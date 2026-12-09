# Instructions projet — Cahier d'entretien auto

Ce dépôt contient un cahier d'entretien automobile dans `cahier-entretien/`, organisé par marque puis par modèle (`cahier-entretien/<marque>/<modele>.md`).

## Ajout automatique d'un modèle

Quand l'utilisateur mentionne une marque et/ou un modèle de voiture (ex. « ajoute la Golf », « et la Toyota Yaris ? », « Dacia Sandero »), **sans qu'il ait besoin de le demander explicitement** :

1. **Rechercher** les informations à jour (WebSearch si disponible, sinon connaissances internes) :
   - générations et années de production (se concentrer sur les 15-20 dernières années) ;
   - motorisations essence / diesel / hybride / électrique avec codes moteur ;
   - type de distribution par moteur (chaîne, courroie sèche, courroie humide) et intervalle de remplacement ;
   - intervalles d'entretien constructeur ;
   - points faibles / rappels connus ;
   - prix approximatifs des opérations en France (fourchette indépendant → concession).
2. **Créer la fiche** `cahier-entretien/<marque>/<modele>.md` en suivant strictement la structure de `cahier-entretien/templates/modele-fiche.md` (mêmes sections, mêmes formats de tableaux, prix en €) — **y compris la section 7 « Achat d'occasion (50 000 km et plus) »** orientée budget ≤ 10 000 € / 50 000 – 130 000 km.
3. **Mettre à jour l'index** dans `cahier-entretien/README.md` (tableau « Index des modèles », trié par marque puis modèle).
4. **Régénérer la base SQLite** : `python3 tools/build_kb.py --strict` (doit finir sans avertissement) puis `python3 -m unittest tools/test_build_kb.py`.
5. **Committer et pousser** (fiche + README + `data/cahier-entretien.db`) sur la branche de travail avec un message du type `Ajout fiche entretien <Marque> <Modèle>`.

## Skill de recherche d'occasions

Le skill `occasion-reunion` (`.claude/skills/occasion-reunion/SKILL.md`) cherche des bonnes affaires à La Réunion (Leboncoin / Facebook Marketplace, ≤ 10 000 €, 50 000 – 130 000 km) en croisant les annonces avec les fiches du cahier. L'invoquer quand l'utilisateur demande de trouver/évaluer une occasion ou colle une annonce.

## Conventions

- Langue : **français**.
- Prix : fourchettes en euros, pièces + main-d'œuvre incluses, marché français.
- Intervalles : préconisation constructeur, avec recommandation « prudente » quand le terrain le justifie (courroies humides, boîtes à problèmes, etc.).
- Noms de fichiers : minuscules, sans accents (ex. `megane.md`, `c3-aircross.md`).
- Ne jamais présenter les prix comme exacts : ce sont des ordres de grandeur.

## Base de connaissances SQLite

`data/cahier-entretien.db` est générée depuis les Markdown par `tools/build_kb.py` (doc : `data/README.md`). Les Markdown restent la source de vérité : ne jamais éditer la base à la main, la régénérer après toute modification du cahier (fiches, guides, sélection d'annonces). Interrogation en lecture seule : `python3 tools/kb_query.py`.
