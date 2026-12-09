#!/usr/bin/env python3
"""Tests de la base de connaissances : python3 -m unittest tools/test_build_kb.py -v"""
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_kb as kb  # noqa: E402


class ParsingTests(unittest.TestCase):
    def test_prix(self):
        self.assertEqual(kb.parse_prix("900 – 1 400 €"), (900, 1400))
        self.assertEqual(kb.parse_prix("1 000 – 1 600 € avec pompe à eau"), (1000, 1600))
        self.assertEqual(kb.parse_prix("8 000 € +"), (8000, 8000))
        self.assertEqual(kb.parse_prix("120 – 260 € (plus si AGM : 180 – 350 €)"), (120, 260))
        self.assertEqual(kb.parse_prix("vidange 60 000 km (150 – 250 €)"), (150, 250))
        self.assertEqual(kb.parse_prix("mise à jour gratuite → 1 500 – 4 000 €"), (0, 4000))
        self.assertEqual(kb.parse_prix("gratuit (vérifier VIN)"), (0, 0))
        self.assertEqual(kb.parse_prix("variable"), (None, None))
        self.assertEqual(kb.parse_prix("− 10 à 15 % du prix", "%"), (10, 15))
        self.assertEqual(kb.parse_prix("− 900 à 1 400 €"), (900, 1400))

    def test_annees(self):
        self.assertEqual(kb.parse_annees("2008 – 2017"), (2008, 2017))
        self.assertEqual(kb.parse_annees("2021-…"), (2021, None))
        self.assertEqual(kb.parse_annees(None), (None, None))

    def test_echeance(self):
        self.assertEqual(kb.parse_echeance("1 an / 15 000 km"), (1, 15000))
        self.assertEqual(kb.parse_echeance("~80 000 – 120 000 km"), (None, 80000))
        self.assertEqual(kb.parse_echeance("10 ans / 200 000 km"), (10, 200000))

    def test_distribution(self):
        self.assertEqual(kb.type_distribution("courroie humide"), "courroie_humide")
        self.assertEqual(kb.type_distribution("courroie"), "courroie")
        self.assertEqual(kb.type_distribution("chaîne (côté boîte)"), "chaine")
        self.assertEqual(kb.type_distribution("**Chaîne** (nouveau moteur, plus de courroie humide)"), "chaine")
        self.assertEqual(kb.type_distribution("courroie humide (dans l'huile)"), "courroie_humide")

    def test_clean(self):
        self.assertEqual(kb.clean("**gras** et [lien](x.md)"), "gras et lien")


class BuildTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.path = Path(cls.tmp.name) / "kb.db"
        _, cls.report = kb.build(cls.path)
        cls.db = sqlite3.connect(cls.path)

    @classmethod
    def tearDownClass(cls):
        cls.db.close()
        cls.tmp.cleanup()

    def q(self, sql, *args):
        return self.db.execute(sql, args).fetchall()

    def test_pas_d_avertissement(self):
        self.assertEqual(self.report["warnings"], [])

    def test_toutes_les_fiches(self):
        fiches = [p for p in kb.SRC.glob("*/*.md") if p.parent.name != "templates"]
        self.assertEqual(self.q("SELECT COUNT(*) FROM modeles")[0][0], len(fiches))

    def test_chaque_modele_est_complet(self):
        for table in ("generations", "motorisations", "plan_entretien", "points_faibles",
                      "budgets_annuels", "remises_a_niveau", "recommandations"):
            vides = self.q(f"SELECT fiche FROM modeles WHERE id NOT IN (SELECT modele_id FROM {table})")
            self.assertEqual(vides, [], f"modèles sans {table}")

    def test_categories(self):
        self.assertEqual(self.q("SELECT COUNT(*) FROM modeles WHERE categorie IS NULL")[0][0], 0)

    def test_puretech_courroie_humide(self):
        n = self.q("SELECT COUNT(*) FROM v_motorisations WHERE moteur LIKE '%PureTech%' "
                   "AND type_distribution='courroie_humide'")[0][0]
        self.assertGreater(n, 0)

    def test_annonces_rattachees(self):
        self.assertEqual(self.q("SELECT COUNT(*) FROM annonces WHERE modele_id IS NULL")[0][0], 0)
        self.assertEqual(self.q("SELECT score FROM annonces WHERE vehicule LIKE '%C 220 d%'"), [(1,)])

    def test_fts(self):
        docs = {r[0] for r in self.q(
            "SELECT s.document FROM sections_fts JOIN sections s ON s.id=sections_fts.rowid "
            "WHERE sections_fts MATCH 'culbuteurs'")}
        self.assertIn("cahier-entretien/mercedes/classe-c.md", docs)

    def test_fts_sans_accents(self):
        self.assertGreater(self.q("SELECT COUNT(*) FROM sections_fts WHERE sections_fts MATCH 'chaine'")[0][0], 0)

    def test_coherence_prix(self):
        for table, a, b in (("motorisations", "prix_min", "prix_max"), ("plan_entretien", "prix_min", "prix_max"),
                            ("points_faibles", "cout_min", "cout_max"), ("budgets_annuels", "budget_min", "budget_max")):
            self.assertEqual(self.q(f"SELECT COUNT(*) FROM {table} WHERE {a} > {b}")[0][0], 0, table)


if __name__ == "__main__":
    unittest.main()
