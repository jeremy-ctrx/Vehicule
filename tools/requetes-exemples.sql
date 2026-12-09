-- Requêtes d'exemple sur data/cahier-entretien.db
-- Exécution : python3 tools/kb_query.py --file tools/requetes-exemples.sql
-- (ou avec n'importe quel client SQLite : DB Browser for SQLite, sqlite3, DBeaver...)

-- Modèles par catégorie
SELECT categorie, marque, modele, libelle_index FROM v_modeles ORDER BY categorie, marque, modele;

-- Moteurs à courroie humide (PureTech, EcoBoost...) : l'échéance la plus risquée
SELECT marque, modele, moteur, code, annees_txt, remplacement, prix_txt
FROM v_motorisations WHERE type_distribution = 'courroie_humide' ORDER BY marque, modele;

-- Répartition chaîne / courroie par marque
SELECT marque, type_distribution, COUNT(*) AS nb
FROM v_motorisations GROUP BY marque, type_distribution ORDER BY marque, nb DESC;

-- Entretien attendu entre 50 000 et 130 000 km pour un modèle (ici Yaris)
SELECT echeance, operations, prix_txt FROM v_plan_entretien
WHERE modele = 'Yaris' AND (km BETWEEN 50000 AND 130000 OR km IS NULL) ORDER BY ordre;

-- Les 15 pannes connues les plus chères
SELECT marque, modele, probleme, concernes, cout_txt
FROM v_points_faibles WHERE cout_max IS NOT NULL ORDER BY cout_max DESC LIMIT 15;

-- Modèles les moins chers à entretenir (meilleur budget annuel bas de fourchette)
SELECT marque, modele, MIN(budget_min) AS budget_min, MIN(budget_max) AS budget_max
FROM v_budgets GROUP BY marque, modele ORDER BY budget_min, budget_max LIMIT 10;

-- Annonces suivies : classement par score puis écart prix réel
SELECT numero, vehicule, annee, km, prix_affiche, prix_reel_min, prix_reel_max, score, verdict
FROM v_annonces ORDER BY score DESC, prix_reel_max;

-- Recherche plein texte (insensible aux accents) : « dilution d'huile »
SELECT s.document, s.titre, s.sous_section, snippet(sections_fts, 2, '[', ']', '…', 12) AS extrait
FROM sections_fts JOIN sections s ON s.id = sections_fts.rowid
WHERE sections_fts MATCH '"dilution"' ORDER BY rank LIMIT 10;

-- Barème de négociation
SELECT constat, decote_txt FROM bareme_negociation;
