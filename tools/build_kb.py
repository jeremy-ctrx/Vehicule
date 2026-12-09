#!/usr/bin/env python3
"""Construit la base de connaissances SQLite du cahier d'entretien.

Source : les fichiers Markdown de ``cahier-entretien/`` (fiches modèles,
guides, sélection d'annonces). La base est entièrement régénérée à chaque
exécution : les Markdown restent la source de vérité.

Usage :
    python3 tools/build_kb.py                       # -> data/cahier-entretien.db
    python3 tools/build_kb.py --out /chemin/x.db    # autre destination
    python3 tools/build_kb.py --dry-run             # parse + contrôles, sans écrire

Les prix sont des ordres de grandeur (fourchettes) : les colonnes *_min/*_max
sont extraites automatiquement du texte et servent au tri / filtrage, le texte
d'origine est toujours conservé dans la colonne *_txt.
"""
from __future__ import annotations

import argparse
import datetime as dt
import logging
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "cahier-entretien"
DEFAULT_OUT = ROOT / "data" / "cahier-entretien.db"
SCHEMA_VERSION = 1

log = logging.getLogger("build_kb")

# --------------------------------------------------------------------------
# Schéma
# --------------------------------------------------------------------------
SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE meta (
    cle    TEXT PRIMARY KEY,
    valeur TEXT
);

CREATE TABLE marques (
    id   INTEGER PRIMARY KEY,
    nom  TEXT NOT NULL UNIQUE,
    slug TEXT NOT NULL UNIQUE
);

CREATE TABLE modeles (
    id               INTEGER PRIMARY KEY,
    marque_id        INTEGER NOT NULL REFERENCES marques(id),
    nom              TEXT NOT NULL,
    slug             TEXT NOT NULL,
    libelle_index    TEXT,          -- libellé de l'index README (avec générations)
    categorie        TEXT,          -- Citadines, Compactes, SUV...
    fiche            TEXT NOT NULL UNIQUE, -- chemin relatif du Markdown
    avertissement    TEXT,          -- bloc citation d'en-tête
    base_entretien   TEXT,          -- intro section 3 (intervalle constructeur)
    achat_cible      TEXT,          -- intro section 7 (quoi viser <= 10 000 EUR)
    UNIQUE (marque_id, slug)
);

CREATE TABLE generations (
    id          INTEGER PRIMARY KEY,
    modele_id   INTEGER NOT NULL REFERENCES modeles(id) ON DELETE CASCADE,
    ordre       INTEGER NOT NULL,
    nom         TEXT NOT NULL,
    annees_txt  TEXT,
    annee_debut INTEGER,
    annee_fin   INTEGER,           -- NULL = toujours produite
    remarques   TEXT
);

CREATE TABLE motorisations (
    id                INTEGER PRIMARY KEY,
    modele_id         INTEGER NOT NULL REFERENCES modeles(id) ON DELETE CASCADE,
    ordre             INTEGER NOT NULL,
    energie           TEXT,        -- Essence, Diesel, Hybride, Électrique...
    moteur            TEXT NOT NULL,
    code              TEXT,
    annees_txt        TEXT,
    annee_debut       INTEGER,
    annee_fin         INTEGER,
    distribution      TEXT,        -- texte d'origine
    type_distribution TEXT,        -- chaine | courroie | courroie_humide | mixte | sans | autre | NULL (non renseigné)
    remplacement      TEXT,        -- intervalle de remplacement distribution
    remarques         TEXT,
    prix_txt          TEXT,
    prix_min          INTEGER,
    prix_max          INTEGER
);

CREATE TABLE plan_entretien (
    id         INTEGER PRIMARY KEY,
    modele_id  INTEGER NOT NULL REFERENCES modeles(id) ON DELETE CASCADE,
    ordre      INTEGER NOT NULL,
    echeance   TEXT NOT NULL,
    annees     INTEGER,            -- échéance en années (si indiquée)
    km         INTEGER,            -- échéance en km (si indiquée)
    operations TEXT,
    prix_txt   TEXT,
    prix_min   INTEGER,
    prix_max   INTEGER
);

CREATE TABLE specificites (
    id        INTEGER PRIMARY KEY,
    modele_id INTEGER NOT NULL REFERENCES modeles(id) ON DELETE CASCADE,
    sujet     TEXT NOT NULL,       -- moteur / boîte concerné(e)
    ordre     INTEGER NOT NULL,
    texte     TEXT NOT NULL
);

CREATE TABLE points_faibles (
    id        INTEGER PRIMARY KEY,
    modele_id INTEGER NOT NULL REFERENCES modeles(id) ON DELETE CASCADE,
    ordre     INTEGER NOT NULL,
    probleme  TEXT NOT NULL,
    concernes TEXT,
    symptome  TEXT,
    cout_txt  TEXT,
    cout_min  INTEGER,
    cout_max  INTEGER
);

CREATE TABLE budgets_annuels (
    id         INTEGER PRIMARY KEY,
    modele_id  INTEGER NOT NULL REFERENCES modeles(id) ON DELETE CASCADE,
    ordre      INTEGER NOT NULL,
    profil     TEXT NOT NULL,
    budget_txt TEXT,
    budget_min INTEGER,
    budget_max INTEGER
);

CREATE TABLE remises_a_niveau (
    id         INTEGER PRIMARY KEY,
    modele_id  INTEGER NOT NULL REFERENCES modeles(id) ON DELETE CASCADE,
    ordre      INTEGER NOT NULL,
    cas        TEXT NOT NULL,
    budget_txt TEXT,
    budget_min INTEGER,
    budget_max INTEGER
);

CREATE TABLE notes_achat (            -- paragraphes « **Libellé** : texte » de la section 7
    id        INTEGER PRIMARY KEY,
    modele_id INTEGER NOT NULL REFERENCES modeles(id) ON DELETE CASCADE,
    ordre     INTEGER NOT NULL,
    libelle   TEXT NOT NULL,
    texte     TEXT NOT NULL
);

CREATE TABLE recommandations (
    id        INTEGER PRIMARY KEY,
    modele_id INTEGER NOT NULL REFERENCES modeles(id) ON DELETE CASCADE,
    type      TEXT NOT NULL CHECK (type IN ('privilegier', 'eviter')),
    texte     TEXT NOT NULL
);

CREATE TABLE annonces (
    id               INTEGER PRIMARY KEY,
    numero           INTEGER NOT NULL UNIQUE,
    vehicule         TEXT NOT NULL,
    modele_id        INTEGER REFERENCES modeles(id),
    annee            INTEGER,
    km               INTEGER,
    annee_km_txt     TEXT,
    carburant        TEXT,
    prix_affiche_txt TEXT,
    prix_affiche     INTEGER,
    prix_initial     INTEGER,      -- prix barré (↘) si baisse
    prix_reel_txt    TEXT,
    prix_reel_min    INTEGER,
    prix_reel_max    INTEGER,
    score            INTEGER,      -- nombre d'étoiles (1-3), NULL si non noté
    verdict          TEXT,
    detail           TEXT
);

CREATE TABLE tarifs (                -- guide-tarifs.md
    id        INTEGER PRIMARY KEY,
    categorie TEXT NOT NULL,
    operation TEXT NOT NULL,
    detail    TEXT,                  -- fréquence / durée de vie / remarque
    prix_txt  TEXT,
    prix_min  INTEGER,
    prix_max  INTEGER
);

CREATE TABLE bareme_negociation (    -- guide-achat-occasion.md §5
    id          INTEGER PRIMARY KEY,
    constat     TEXT NOT NULL,
    decote_txt  TEXT,
    decote_min  INTEGER,
    decote_max  INTEGER,
    en_pourcent INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE configurations_a_fuir ( -- guide-achat-occasion.md §6
    id            INTEGER PRIMARY KEY,
    configuration TEXT NOT NULL,
    raison        TEXT
);

-- Texte intégral de chaque section, pour la recherche plein texte.
CREATE TABLE sections (
    id           INTEGER PRIMARY KEY,
    document     TEXT NOT NULL,      -- chemin relatif du Markdown
    modele_id    INTEGER REFERENCES modeles(id),
    titre        TEXT NOT NULL,
    sous_section TEXT,
    contenu      TEXT NOT NULL
);

CREATE VIRTUAL TABLE sections_fts USING fts5(
    titre, sous_section, contenu,
    content='sections', content_rowid='id',
    tokenize="unicode61 remove_diacritics 2"
);

CREATE INDEX ix_modeles_marque    ON modeles(marque_id);
CREATE INDEX ix_motor_modele      ON motorisations(modele_id);
CREATE INDEX ix_motor_code        ON motorisations(code);
CREATE INDEX ix_motor_distrib     ON motorisations(type_distribution);
CREATE INDEX ix_plan_modele       ON plan_entretien(modele_id);
CREATE INDEX ix_pf_modele         ON points_faibles(modele_id);
CREATE INDEX ix_annonces_modele   ON annonces(modele_id);

-- Vues pratiques -----------------------------------------------------------
CREATE VIEW v_modeles AS
SELECT mo.id, ma.nom AS marque, mo.nom AS modele, mo.categorie, mo.libelle_index, mo.fiche
FROM modeles mo JOIN marques ma ON ma.id = mo.marque_id;

CREATE VIEW v_motorisations AS
SELECT ma.nom AS marque, mo.nom AS modele, m.energie, m.moteur, m.code,
       m.annees_txt, m.annee_debut, m.annee_fin, m.type_distribution,
       m.distribution, m.remplacement, m.prix_txt, m.prix_min, m.prix_max, m.remarques
FROM motorisations m
JOIN modeles mo ON mo.id = m.modele_id
JOIN marques ma ON ma.id = mo.marque_id;

CREATE VIEW v_plan_entretien AS
SELECT ma.nom AS marque, mo.nom AS modele, p.ordre, p.echeance, p.annees, p.km,
       p.operations, p.prix_txt, p.prix_min, p.prix_max
FROM plan_entretien p
JOIN modeles mo ON mo.id = p.modele_id
JOIN marques ma ON ma.id = mo.marque_id;

CREATE VIEW v_points_faibles AS
SELECT ma.nom AS marque, mo.nom AS modele, pf.probleme, pf.concernes, pf.symptome,
       pf.cout_txt, pf.cout_min, pf.cout_max
FROM points_faibles pf
JOIN modeles mo ON mo.id = pf.modele_id
JOIN marques ma ON ma.id = mo.marque_id;

CREATE VIEW v_budgets AS
SELECT ma.nom AS marque, mo.nom AS modele, b.profil, b.budget_txt, b.budget_min, b.budget_max
FROM budgets_annuels b
JOIN modeles mo ON mo.id = b.modele_id
JOIN marques ma ON ma.id = mo.marque_id;

CREATE VIEW v_annonces AS
SELECT a.numero, a.vehicule, ma.nom AS marque, mo.nom AS modele, mo.fiche,
       a.annee, a.km, a.carburant, a.prix_affiche, a.prix_initial,
       a.prix_reel_min, a.prix_reel_max, a.score, a.verdict
FROM annonces a
LEFT JOIN modeles mo ON mo.id = a.modele_id
LEFT JOIN marques ma ON ma.id = mo.marque_id;
"""

# --------------------------------------------------------------------------
# Utilitaires de parsing
# --------------------------------------------------------------------------
NUM = r"\d{1,3}(?:[ \u00a0\u202f]\d{3})+|\d+"
PRICE_RE = re.compile(
    rf"(?P<a>{NUM})(?:\s*(?:[–\-]|à)\s*(?P<b>{NUM}))?\s*(?P<unit>€|%)"
)
YEAR_RE = re.compile(r"(?<!\d)((?:19|20)\d{2})(?!\d)")
KM_RE = re.compile(rf"({NUM})(?:\s*[–\-]\s*(?:{NUM}))?\s*km")
ANS_RE = re.compile(r"(\d+)\s*ans?\b")
LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")


def to_int(s: str | None) -> int | None:
    if s is None:
        return None
    digits = re.sub(r"\D", "", s)
    return int(digits) if digits else None


def clean(s: str | None) -> str | None:
    """Retire la mise en forme Markdown (gras, italique, liens) et normalise les espaces."""
    if s is None:
        return None
    s = LINK_RE.sub(r"\1", s)
    s = s.replace("**", "").replace("__", "")
    s = re.sub(r"(?<!\w)\*(?!\s)([^*]+)(?<!\s)\*(?!\w)", r"\1", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s or None


def strip_parens(s: str) -> str:
    prev = None
    while prev != s:
        prev = s
        s = re.sub(r"\([^()]*\)", "", s)
    return s


def parse_prix(s: str | None, unit: str = "€") -> tuple[int | None, int | None]:
    """Extrait (min, max) en euros d'un texte de prix. Ignore les parenthèses."""
    if not s:
        return None, None
    def extract(text: str) -> list[int]:
        values: list[int] = []
        for m in PRICE_RE.finditer(text):
            if m.group("unit") != unit:
                continue
            values.append(to_int(m.group("a")))
            if m.group("b"):
                values.append(to_int(m.group("b")))
        return values

    # Les parenthèses contiennent souvent un détail (« plus si AGM : ... ») :
    # on ne s'en sert qu'à défaut de montant dans le texte principal.
    values = extract(strip_parens(s)) or extract(s)
    if not values:
        if unit == "€" and re.search(r"\bgratuit", s, re.I):
            return 0, 0
        return None, None
    if unit == "€" and re.search(r"\bgratuit", strip_parens(s), re.I):
        values.append(0)  # ex. « mise à jour gratuite → 1 500 – 4 000 € »
    return min(values), max(values)


def parse_annees(s: str | None) -> tuple[int | None, int | None]:
    if not s:
        return None, None
    years = [int(y) for y in YEAR_RE.findall(s)]
    if not years:
        return None, None
    debut = years[0]
    if len(years) > 1:
        return debut, years[-1]
    # « 2021 – … » / « 2019-... » / « depuis 2020 » => toujours produite
    return debut, None


def parse_echeance(s: str) -> tuple[int | None, int | None]:
    ans = ANS_RE.search(s)
    km = KM_RE.search(s)
    return (int(ans.group(1)) if ans else None, to_int(km.group(1)) if km else None)


def type_distribution(s: str | None) -> str | None:
    if not s:
        return None
    t = s.lower()
    if t.strip(" —-") == "":
        return None
    if "/" in t and "courroie" in t and re.search(r"cha[iî]ne", t):
        return "mixte"  # ligne regroupant plusieurs moteurs (ex. « Courroie (F4R) / chaîne (M5M) »)
    # Le premier type cité fait foi : « Chaîne (plus de courroie humide) » => chaine.
    m = re.search(r"courroie(?:\s+(?:de distribution\s+)?(?:humide|à bain d'huile|dans l'huile))?|cha[iî]ne|pignon", t)
    if m:
        w = m.group(0)
        if w.startswith("courroie"):
            return "courroie_humide" if w != "courroie" else "courroie"
        return "chaine"
    if "aucune" in t or "électrique" in t or t.strip() in {"sans"}:
        return "sans"
    return "autre"


def normalise_energie(s: str | None) -> str | None:
    if not s:
        return None
    t = s.lower()
    has_h = "hybride" in t
    has_e = "électrique" in t or "electrique" in t
    if "diesel" in t:
        return "Diesel"
    if "essence" in t:
        return "Essence"
    if has_h and has_e:
        return "Hybride / Électrique"
    if has_h:
        return "Hybride"
    if has_e:
        return "Électrique"
    return clean(s)


def slugify(s: str) -> str:
    import unicodedata

    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


# --------------------------------------------------------------------------
# Découpage Markdown
# --------------------------------------------------------------------------
class Section:
    def __init__(self, level: int, title: str):
        self.level = level
        self.title = title
        self.lines: list[str] = []
        self.children: list["Section"] = []

    def text(self) -> str:
        return "\n".join(self.lines).strip()

    def all_text(self) -> str:
        parts = [self.text()]
        for c in self.children:
            parts.append(f"### {c.title}\n{c.text()}")
        return "\n\n".join(p for p in parts if p).strip()


def split_markdown(md: str) -> tuple[str, list[str], list[Section]]:
    """Retourne (titre H1, lignes du préambule, sections H2 avec sous-sections H3)."""
    title = ""
    preamble: list[str] = []
    sections: list[Section] = []
    cur2: Section | None = None
    cur3: Section | None = None
    for line in md.splitlines():
        if line.startswith("# ") and not title:
            title = line[2:].strip()
            continue
        if line.startswith("## "):
            cur2 = Section(2, line[3:].strip())
            sections.append(cur2)
            cur3 = None
            continue
        if line.startswith("### ") and cur2 is not None:
            cur3 = Section(3, line[4:].strip())
            cur2.children.append(cur3)
            continue
        target = cur3 or cur2
        (target.lines if target else preamble).append(line)
    return title, preamble, sections


def parse_tables(lines: list[str]) -> list[tuple[list[str], list[list[str]]]]:
    """Extrait les tableaux Markdown d'une liste de lignes -> [(entêtes, lignes)]."""
    tables = []
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        nxt = lines[i + 1].strip() if i + 1 < len(lines) else ""
        if line.startswith("|") and re.match(r"^\|[\s:\-|]+\|$", nxt):
            header = split_row(line)
            rows = []
            i += 2
            while i < len(lines) and lines[i].strip().startswith("|"):
                cells = split_row(lines[i].strip())
                cells += [""] * (len(header) - len(cells))
                rows.append(cells[: len(header)])
                i += 1
            tables.append((header, rows))
            continue
        i += 1
    return tables


def split_row(line: str) -> list[str]:
    inner = line.strip().strip("|")
    return [c.strip() for c in inner.split("|")]


def paragraphs(lines: list[str]) -> list[str]:
    """Paragraphes hors tableaux et hors listes."""
    out, buf = [], []
    for line in lines:
        s = line.strip()
        if not s or s.startswith("|") or s.startswith("- ") or s.startswith("* "):
            if buf:
                out.append(" ".join(buf))
                buf = []
            continue
        buf.append(s)
    if buf:
        out.append(" ".join(buf))
    return out


def bullets(lines: list[str]) -> list[str]:
    out = []
    for line in lines:
        s = line.strip()
        if s.startswith("- ") or s.startswith("* "):
            out.append(s[2:].strip())
        elif out and s and not s.startswith("|") and line.startswith("  "):
            out[-1] += " " + s  # continuation d'item
    return out


def find_section(sections: list[Section], number: int) -> Section | None:
    for s in sections:
        if re.match(rf"^{number}\.\s", s.title):
            return s
    return None


def col(header: list[str], *keys: str) -> int | None:
    for i, h in enumerate(header):
        hl = h.lower()
        if any(k in hl for k in keys):
            return i
    return None


# --------------------------------------------------------------------------
# Lecture de l'index README (catégories et libellés)
# --------------------------------------------------------------------------
def parse_index(readme: Path) -> dict[str, dict]:
    info: dict[str, dict] = {}
    if not readme.exists():
        return info
    _, _, sections = split_markdown(readme.read_text(encoding="utf-8"))
    for s in sections:
        if "index" not in s.title.lower():
            continue
        for sub in s.children:
            categorie = re.sub(r"^[^\wÀ-ÿ]+", "", sub.title).strip()
            for header, rows in parse_tables(sub.lines):
                for r in rows:
                    m = LINK_RE.search(r[-1])
                    if not m:
                        continue
                    info[m.group(2)] = {
                        "marque": clean(r[0]),
                        "libelle": clean(r[1]),
                        "categorie": categorie,
                    }
    return info


# --------------------------------------------------------------------------
# Construction
# --------------------------------------------------------------------------
class Builder:
    def __init__(self, conn: sqlite3.Connection):
        self.db = conn
        self.marques: dict[str, int] = {}
        self.fiche_ids: dict[str, int] = {}
        self.warnings: list[str] = []

    # -- helpers --
    def warn(self, msg: str) -> None:
        self.warnings.append(msg)
        log.warning(msg)

    def add_section(self, document: str, modele_id: int | None, titre: str,
                    sous: str | None, contenu: str) -> None:
        contenu = contenu.strip()
        if not contenu:
            return
        self.db.execute(
            "INSERT INTO sections(document, modele_id, titre, sous_section, contenu) VALUES (?,?,?,?,?)",
            (document, modele_id, titre, sous, contenu),
        )

    def marque_id(self, nom: str) -> int:
        if nom not in self.marques:
            cur = self.db.execute("INSERT INTO marques(nom, slug) VALUES (?, ?)", (nom, slugify(nom)))
            self.marques[nom] = cur.lastrowid
        return self.marques[nom]

    # -- fiches --
    def load_fiche(self, path: Path, index: dict[str, dict]) -> None:
        rel_src = path.relative_to(SRC).as_posix()       # ex. toyota/yaris.md
        rel = path.relative_to(ROOT).as_posix()          # ex. cahier-entretien/toyota/yaris.md
        md = path.read_text(encoding="utf-8")
        h1, preamble, sections = split_markdown(md)
        idx = index.get(rel_src, {})
        if not idx:
            self.warn(f"{rel}: absent de l'index README (catégorie inconnue)")

        titre = re.sub(r"\s+—\s+Cahier d'entretien\s*$", "", h1).strip()
        marque = idx.get("marque") or path.parent.name.capitalize()
        nom = titre
        for prefix in (marque, path.parent.name):
            if nom.lower().startswith(prefix.lower() + " "):
                nom = nom[len(prefix) + 1:]
                break
        avertissement = clean(" ".join(l.lstrip("> ").strip() for l in preamble if l.startswith(">")))

        s3 = find_section(sections, 3)
        s7 = find_section(sections, 7)
        base = clean(" ".join(paragraphs(s3.lines))) if s3 else None
        achat_par = paragraphs(s7.lines) if s7 else []
        achat_cible = clean(next((p for p in achat_par if not p.startswith("**")), None))

        cur = self.db.execute(
            """INSERT INTO modeles(marque_id, nom, slug, libelle_index, categorie, fiche,
                                   avertissement, base_entretien, achat_cible)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (self.marque_id(marque), nom, path.stem, idx.get("libelle"), idx.get("categorie"),
             rel, avertissement, base, achat_cible),
        )
        mid = cur.lastrowid
        self.fiche_ids[rel_src] = mid

        for s in sections:
            self.add_section(rel, mid, s.title, None, s.text())
            for c in s.children:
                self.add_section(rel, mid, s.title, c.title, c.text())

        self._generations(rel, mid, find_section(sections, 1))
        self._motorisations(rel, mid, find_section(sections, 2))
        self._plan(rel, mid, s3)
        self._specificites(rel, mid, find_section(sections, 4))
        self._points_faibles(rel, mid, find_section(sections, 5))
        self._budgets(rel, mid, find_section(sections, 6))
        self._achat(rel, mid, s7)

    def _generations(self, rel, mid, sec):
        if not sec:
            return self.warn(f"{rel}: section 1 manquante")
        for header, rows in parse_tables(sec.lines):
            for i, r in enumerate(rows, 1):
                d, f = parse_annees(r[1] if len(r) > 1 else None)
                self.db.execute(
                    "INSERT INTO generations(modele_id, ordre, nom, annees_txt, annee_debut, annee_fin, remarques) VALUES (?,?,?,?,?,?,?)",
                    (mid, i, clean(r[0]), clean(r[1]) if len(r) > 1 else None, d, f,
                     clean(r[2]) if len(r) > 2 else None),
                )

    def _motorisations(self, rel, mid, sec):
        if not sec:
            return self.warn(f"{rel}: section 2 manquante")
        ordre = 0
        blocks = [(None, sec.lines)] + [(c.title, c.lines) for c in sec.children]
        for energie_titre, lines in blocks:
            energie = normalise_energie(energie_titre)
            for header, rows in parse_tables(lines):
                c_mot = col(header, "moteur", "version")
                c_code = col(header, "code")
                c_ann = col(header, "année")
                c_dist = next((i for i, h in enumerate(header) if h.lower() == "distribution"), None)
                c_rempl = col(header, "remplacement")
                c_prix = col(header, "prix")
                used = {c for c in (c_mot, c_code, c_ann, c_dist, c_rempl, c_prix) if c is not None}
                for r in rows:
                    if c_mot is None or not clean(r[c_mot]):
                        continue
                    ordre += 1
                    extra = [f"{header[i]} : {clean(r[i])}" if header[i].lower() not in ("remarques", "entretien")
                             else clean(r[i]) for i in range(len(header)) if i not in used and clean(r[i])]
                    dist = clean(r[c_dist]) if c_dist is not None else None
                    ann = clean(r[c_ann]) if c_ann is not None else None
                    prix = clean(r[c_prix]) if c_prix is not None else None
                    d, f = parse_annees(ann)
                    pmin, pmax = parse_prix(prix)
                    tdist = type_distribution(dist)
                    if tdist is None and energie == "Électrique":
                        tdist = "sans"
                    self.db.execute(
                        """INSERT INTO motorisations(modele_id, ordre, energie, moteur, code, annees_txt,
                               annee_debut, annee_fin, distribution, type_distribution, remplacement,
                               remarques, prix_txt, prix_min, prix_max)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (mid, ordre, energie, clean(r[c_mot]), clean(r[c_code]) if c_code is not None else None,
                         ann, d, f, dist, tdist, clean(r[c_rempl]) if c_rempl is not None else None,
                         " ; ".join(extra) or None, prix, pmin, pmax),
                    )
        if ordre == 0:
            self.warn(f"{rel}: aucune motorisation extraite")

    def _plan(self, rel, mid, sec):
        if not sec:
            return self.warn(f"{rel}: section 3 manquante")
        n = 0
        for header, rows in parse_tables(sec.lines):
            c_ops = col(header, "opération")
            c_prix = col(header, "prix")
            for r in rows:
                n += 1
                ech = clean(r[0])
                ans, km = parse_echeance(ech or "")
                prix = clean(r[c_prix]) if c_prix is not None else None
                pmin, pmax = parse_prix(prix)
                self.db.execute(
                    """INSERT INTO plan_entretien(modele_id, ordre, echeance, annees, km, operations,
                           prix_txt, prix_min, prix_max) VALUES (?,?,?,?,?,?,?,?,?)""",
                    (mid, n, ech, ans, km, clean(r[c_ops]) if c_ops is not None else None, prix, pmin, pmax),
                )
        if n == 0:
            self.warn(f"{rel}: plan d'entretien vide")

    def _specificites(self, rel, mid, sec):
        if not sec:
            return self.warn(f"{rel}: section 4 manquante")
        blocks = [(c.title, c.lines) for c in sec.children] or [("Général", sec.lines)]
        for sujet, lines in blocks:
            items = bullets(lines) or paragraphs(lines)
            for i, t in enumerate(items, 1):
                self.db.execute(
                    "INSERT INTO specificites(modele_id, sujet, ordre, texte) VALUES (?,?,?,?)",
                    (mid, clean(sujet), i, clean(t)),
                )

    def _points_faibles(self, rel, mid, sec):
        if not sec:
            return self.warn(f"{rel}: section 5 manquante")
        n = 0
        for header, rows in parse_tables(sec.lines):
            c_conc = col(header, "concern")
            c_sym = col(header, "symptôme")
            c_cout = col(header, "coût", "cout", "prix")
            for r in rows:
                n += 1
                cout = clean(r[c_cout]) if c_cout is not None else None
                cmin, cmax = parse_prix(cout)
                self.db.execute(
                    """INSERT INTO points_faibles(modele_id, ordre, probleme, concernes, symptome,
                           cout_txt, cout_min, cout_max) VALUES (?,?,?,?,?,?,?,?)""",
                    (mid, n, clean(r[0]), clean(r[c_conc]) if c_conc is not None else None,
                     clean(r[c_sym]) if c_sym is not None else None, cout, cmin, cmax),
                )

    def _budgets(self, rel, mid, sec):
        if not sec:
            return self.warn(f"{rel}: section 6 manquante")
        n = 0
        for header, rows in parse_tables(sec.lines):
            for r in rows:
                n += 1
                b = clean(r[1]) if len(r) > 1 else None
                bmin, bmax = parse_prix(b)
                self.db.execute(
                    "INSERT INTO budgets_annuels(modele_id, ordre, profil, budget_txt, budget_min, budget_max) VALUES (?,?,?,?,?,?)",
                    (mid, n, clean(r[0]), b, bmin, bmax),
                )

    def _achat(self, rel, mid, sec):
        if not sec:
            return self.warn(f"{rel}: section 7 « Achat d'occasion » manquante")
        n = 0
        for p in paragraphs(sec.lines):
            m = re.match(r"^\*\*(.+?)\*\*\s*:?\s*(.*)$", p)
            if m:
                lib = clean(m.group(1)).rstrip(" :.")
                texte = clean(m.group(2)) or lib
                n += 1
                self.db.execute(
                    "INSERT INTO notes_achat(modele_id, ordre, libelle, texte) VALUES (?,?,?,?)",
                    (mid, n, lib, texte),
                )
        for i, (header, rows) in enumerate(parse_tables(sec.lines)):
            for j, r in enumerate(rows, 1):
                b = clean(r[1]) if len(r) > 1 else None
                bmin, bmax = parse_prix(b)
                self.db.execute(
                    "INSERT INTO remises_a_niveau(modele_id, ordre, cas, budget_txt, budget_min, budget_max) VALUES (?,?,?,?,?,?)",
                    (mid, j, clean(r[0]), b, bmin, bmax),
                )
        for b in bullets(sec.lines):
            kind = "privilegier" if "✅" in b else "eviter" if "❌" in b else None
            if not kind:
                continue
            texte = re.sub(r"^[✅❌]\s*\*\*[^*]+\*\*\s*:\s*", "", b)
            self.db.execute(
                "INSERT INTO recommandations(modele_id, type, texte) VALUES (?,?,?)",
                (mid, kind, clean(texte)),
            )

    # -- guides --
    def load_guide_tarifs(self, path: Path) -> None:
        rel = path.relative_to(ROOT).as_posix()
        _, _, sections = split_markdown(path.read_text(encoding="utf-8"))
        for s in sections:
            self.add_section(rel, None, s.title, None, s.all_text())
            for header, rows in parse_tables(s.lines):
                c_prix = col(header, "prix", "taux", "coût")
                for r in rows:
                    detail = " ; ".join(clean(r[i]) for i in range(1, len(header))
                                        if i != c_prix and clean(r[i])) or None
                    prix = clean(r[c_prix]) if c_prix is not None else None
                    pmin, pmax = parse_prix(prix)
                    self.db.execute(
                        "INSERT INTO tarifs(categorie, operation, detail, prix_txt, prix_min, prix_max) VALUES (?,?,?,?,?,?)",
                        (s.title, clean(r[0]), detail, prix, pmin, pmax),
                    )

    def load_guide_achat(self, path: Path) -> None:
        rel = path.relative_to(ROOT).as_posix()
        _, _, sections = split_markdown(path.read_text(encoding="utf-8"))
        for s in sections:
            self.add_section(rel, None, s.title, None, s.text())
            for c in s.children:
                self.add_section(rel, None, s.title, c.title, c.text())
            t = s.title.lower()
            for header, rows in parse_tables(s.lines):
                if "négociation" in t:
                    for r in rows:
                        dec = clean(r[1])
                        pct = "%" in (dec or "")
                        dmin, dmax = parse_prix(dec, "%" if pct else "€")
                        self.db.execute(
                            "INSERT INTO bareme_negociation(constat, decote_txt, decote_min, decote_max, en_pourcent) VALUES (?,?,?,?,?)",
                            (clean(r[0]), dec, dmin, dmax, int(pct)),
                        )
                elif "fuir" in t:
                    for r in rows:
                        self.db.execute(
                            "INSERT INTO configurations_a_fuir(configuration, raison) VALUES (?,?)",
                            (clean(r[0]), clean(r[1]) if len(r) > 1 else None),
                        )

    def load_selection(self, path: Path) -> None:
        rel = path.relative_to(ROOT).as_posix()
        _, _, sections = split_markdown(path.read_text(encoding="utf-8"))
        details: dict[int, tuple[str, str]] = {}
        for s in sections:
            self.add_section(rel, None, s.title, None, s.text())
            for c in s.children:
                m = re.match(r"^(\d+)\.", c.title)
                if m:
                    details[int(m.group(1))] = (c.title, c.text())
                    self.add_section(rel, None, s.title, c.title, c.text())
        for s in sections:
            if "classement" not in s.title.lower():
                continue
            for header, rows in parse_tables(s.lines):
                h = [x.lower() for x in header]
                ix = lambda *k: col(header, *k)  # noqa: E731
                for r in rows:
                    num = to_int(r[0])
                    if num is None:
                        continue
                    veh = clean(r[ix("véhicule")])
                    ak = clean(r[ix("année")])
                    annee = km = None
                    if ak:
                        parts = re.split(r"\s+/\s+", ak, maxsplit=1)
                        y = YEAR_RE.search(parts[0])
                        annee = int(y.group(1)) if y else None
                        km = to_int(parts[1]) if len(parts) > 1 else None
                    pa = clean(r[ix("prix affiché")])
                    pa_main = strip_parens(pa or "")
                    paff, _ = parse_prix(pa_main)
                    m_init = re.search(r"↘\s*(" + NUM + ")", pa or "")
                    pr = clean(r[ix("prix réel")])
                    pr_min, pr_max = parse_prix(pr)
                    sc = r[ix("score")]
                    score = sc.count("★") or None
                    title, detail = details.get(num, (None, None))
                    modele_id = None
                    if detail:
                        lm = re.search(r"\*\*Fiche\*\*\s*:\s*\[[^\]]*\]\(([^)]+)\)", detail)
                        if lm:
                            modele_id = self.fiche_ids.get(lm.group(1))
                    if modele_id is None:
                        self.warn(f"{rel}: annonce n°{num} non rattachée à une fiche")
                    self.db.execute(
                        """INSERT INTO annonces(numero, vehicule, modele_id, annee, km, annee_km_txt, carburant,
                               prix_affiche_txt, prix_affiche, prix_initial, prix_reel_txt, prix_reel_min,
                               prix_reel_max, score, verdict, detail)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (num, veh, modele_id, annee, km, ak, clean(r[ix("carburant")]), pa, paff,
                         to_int(m_init.group(1)) if m_init else None, pr, pr_min, pr_max, score,
                         clean(r[ix("verdict")]), clean(detail)),
                    )

    def load_other(self, path: Path) -> None:
        rel = path.relative_to(ROOT).as_posix()
        _, _, sections = split_markdown(path.read_text(encoding="utf-8"))
        for s in sections:
            self.add_section(rel, None, s.title, None, s.all_text())


def git_commit() -> str | None:
    try:
        return subprocess.check_output(
            ["git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"], text=True, stderr=subprocess.DEVNULL
        ).strip()
    except Exception:
        return None


def build(out: Path | None) -> tuple[Path | None, dict]:
    """Construit la base. out=None => base en mémoire (dry-run)."""
    if not SRC.is_dir():
        raise SystemExit(f"Dossier source introuvable : {SRC}")

    tmp_path = None
    if out is None:
        conn = sqlite3.connect(":memory:")
    else:
        out.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".kb-", suffix=".db", dir=out.parent)
        os.close(fd)
        tmp_path = Path(tmp)
        conn = sqlite3.connect(tmp_path)

    try:
        conn.executescript(SCHEMA)
        b = Builder(conn)
        index = parse_index(SRC / "README.md")
        fiches = sorted(p for p in SRC.glob("*/*.md") if p.parent.name != "templates")
        for p in fiches:
            log.info("fiche %s", p.relative_to(ROOT))
            b.load_fiche(p, index)
        for rel in index:
            if rel not in b.fiche_ids:
                b.warn(f"index README : {rel} référencé mais fichier absent")

        special = {
            "guide-tarifs.md": b.load_guide_tarifs,
            "guide-achat-occasion.md": b.load_guide_achat,
            "selection-occasions-reunion.md": b.load_selection,
        }
        for p in sorted(SRC.glob("*.md")):
            special.get(p.name, b.load_other)(p)

        conn.execute("INSERT INTO sections_fts(sections_fts) VALUES ('rebuild')")
        stats = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in (
            "marques", "modeles", "generations", "motorisations", "plan_entretien", "specificites",
            "points_faibles", "budgets_annuels", "remises_a_niveau", "notes_achat", "recommandations",
            "annonces", "tarifs", "bareme_negociation", "configurations_a_fuir", "sections")}
        meta = {
            "schema_version": str(SCHEMA_VERSION),
            "genere_le": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
            "source_commit": git_commit() or "inconnu",
            "source": "cahier-entretien/ (Markdown, source de vérité)",
            "avertissement": "Prix = ordres de grandeur (fourchettes indicatives, marché français), jamais des devis.",
            "nb_avertissements": str(len(b.warnings)),
        }
        conn.executemany("INSERT INTO meta(cle, valeur) VALUES (?,?)", meta.items())
        conn.commit()

        # Contrôles d'intégrité
        problems = conn.execute("PRAGMA foreign_key_check").fetchall()
        if problems:
            raise RuntimeError(f"Clés étrangères invalides : {problems[:5]}")
        if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise RuntimeError("integrity_check KO")
        conn.execute("VACUUM") if out is not None else None
        conn.close()
        if out is not None:
            os.chmod(tmp_path, 0o644)
            os.replace(tmp_path, out)  # remplacement atomique
        return out, {"stats": stats, "warnings": b.warnings}
    except Exception:
        conn.close()
        if tmp_path and tmp_path.exists():
            tmp_path.unlink()
        raise


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT, help=f"fichier SQLite (défaut : {DEFAULT_OUT.relative_to(ROOT)})")
    ap.add_argument("--dry-run", action="store_true", help="parse et contrôle sans écrire de fichier")
    ap.add_argument("--strict", action="store_true", help="code retour 2 s'il y a des avertissements")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING,
                        format="%(levelname)s %(message)s")

    out, report = build(None if args.dry_run else args.out)
    print("Base :", out.relative_to(ROOT) if out and out.is_relative_to(ROOT) else (out or "(dry-run, en mémoire)"))
    for k, v in report["stats"].items():
        print(f"  {k:<22} {v:>5}")
    if report["warnings"]:
        print(f"{len(report['warnings'])} avertissement(s) :")
        for w in report["warnings"]:
            print("  -", w)
        if args.strict:
            return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
