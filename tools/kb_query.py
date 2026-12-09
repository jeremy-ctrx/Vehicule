#!/usr/bin/env python3
"""Interroge la base de connaissances du cahier d'entretien (sans client sqlite3).

Exemples :
    python3 tools/kb_query.py "SELECT * FROM v_modeles"
    python3 tools/kb_query.py --fts "courroie humide"
    python3 tools/kb_query.py --fiche yaris
    python3 tools/kb_query.py --file tools/requetes-exemples.sql
"""
from __future__ import annotations

import argparse
import signal
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB = ROOT / "data" / "cahier-entretien.db"


def show(cur: sqlite3.Cursor, max_width: int) -> None:
    rows = cur.fetchall()
    if cur.description is None:
        return
    cols = [d[0] for d in cur.description]
    cells = [[("" if v is None else " ".join(str(v).split())) for v in r] for r in rows]
    widths = [min(max_width, max([len(c)] + [len(r[i]) for r in cells])) for i, c in enumerate(cols)]

    def fmt(vals):
        return " | ".join((v if len(v) <= w else v[: w - 1] + "…").ljust(w) for v, w in zip(vals, widths))

    print(fmt(cols))
    print("-+-".join("-" * w for w in widths))
    for r in cells:
        print(fmt(r))
    print(f"({len(rows)} ligne(s))\n")


def main(argv=None) -> int:
    if hasattr(signal, "SIGPIPE"):  # sortie tronquée par | head : fin silencieuse
        signal.signal(signal.SIGPIPE, signal.SIG_DFL)
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("sql", nargs="?", help="requête SQL (lecture seule)")
    ap.add_argument("--db", type=Path, default=DEFAULT_DB)
    ap.add_argument("--fts", metavar="TERMES", help="recherche plein texte (syntaxe FTS5)")
    ap.add_argument("--fiche", metavar="SLUG", help="résumé d'un modèle (ex. yaris, classe-c)")
    ap.add_argument("--file", type=Path, help="exécute chaque requête d'un fichier .sql")
    ap.add_argument("--largeur", type=int, default=60, help="largeur max d'une colonne")
    args = ap.parse_args(argv)

    if not args.db.exists():
        print(f"Base absente : {args.db} — lancer d'abord : python3 tools/build_kb.py", file=sys.stderr)
        return 1
    # Lecture seule : aucune requête ne peut modifier la base.
    conn = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)
    try:
        if args.fts:
            show(conn.execute(
                """SELECT s.document, s.titre, s.sous_section,
                          snippet(sections_fts, 2, '[', ']', '…', 12) AS extrait
                   FROM sections_fts JOIN sections s ON s.id = sections_fts.rowid
                   WHERE sections_fts MATCH ? ORDER BY rank LIMIT 25""", (args.fts,)), args.largeur)
        if args.fiche:
            m = conn.execute("SELECT id FROM modeles WHERE slug = ?", (args.fiche,)).fetchone()
            if not m:
                print(f"Modèle inconnu : {args.fiche}", file=sys.stderr)
                return 1
            for titre, q in [
                ("Modèle", "SELECT marque, modele, categorie, libelle_index, fiche FROM v_modeles WHERE id=?"),
                ("Générations", "SELECT nom, annees_txt, remarques FROM generations WHERE modele_id=? ORDER BY ordre"),
                ("Motorisations", "SELECT energie, moteur, code, annees_txt, type_distribution, remplacement, prix_txt FROM motorisations WHERE modele_id=? ORDER BY ordre"),
                ("Plan d'entretien", "SELECT echeance, operations, prix_txt FROM plan_entretien WHERE modele_id=? ORDER BY ordre"),
                ("Points faibles", "SELECT probleme, concernes, cout_txt FROM points_faibles WHERE modele_id=? ORDER BY ordre"),
                ("Budget annuel", "SELECT profil, budget_txt FROM budgets_annuels WHERE modele_id=? ORDER BY ordre"),
                ("Recommandations", "SELECT type, texte FROM recommandations WHERE modele_id=?"),
            ]:
                print(f"== {titre}")
                show(conn.execute(q, (m[0],)), args.largeur)
        if args.file:
            for stmt in [s.strip() for s in args.file.read_text(encoding="utf-8").split(";")]:
                body = "\n".join(l for l in stmt.splitlines() if not l.strip().startswith("--")).strip()
                if not body:
                    continue
                comments = [l.strip("- ").strip() for l in stmt.splitlines() if l.strip().startswith("--")]
                comment = comments[-1] if comments else ""
                print(f"== {comment}" if comment else "==")
                show(conn.execute(body), args.largeur)
        if args.sql:
            show(conn.execute(args.sql), args.largeur)
        if not (args.sql or args.fts or args.fiche or args.file):
            ap.print_help()
    except sqlite3.Error as e:
        print(f"Erreur SQL : {e}", file=sys.stderr)
        return 1
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
