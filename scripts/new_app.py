#!/usr/bin/env python3
"""
Initialise un dossier de candidature propre dans applications/<date>_<company>_<role>/
à partir d'une URL d'offre (HTTP ou Playwright) ou d'un texte de fiche de poste.

Supporte dynamiquement les variantes définies dans master/cv_master.yaml
(ex: primary, hybrid, management, specialist...).

Usage:
    .venv/Scripts/python.exe scripts/new_app.py --company "Acme" --role "Ingenieur Logiciel" --url "https://..."
    .venv/Scripts/python.exe scripts/new_app.py --company "Acme" --role "Tech Lead" --variant hybrid --lang fr
"""

from __future__ import annotations

import argparse
import copy
import re
import sys
import unicodedata
import urllib.request
from datetime import date
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import yaml

ROOT_DIR = Path(__file__).resolve().parent.parent
MASTER_PATH = ROOT_DIR / "master" / "cv_master.yaml"
APPS_DIR = ROOT_DIR / "applications"

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tracker  # noqa: E402


class SimpleTextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._skip = False
        self.chunks: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("script", "style", "noscript", "svg", "nav", "footer"):
            self._skip = True
        elif tag in ("p", "li", "br", "h1", "h2", "h3", "h4", "div", "tr"):
            self.chunks.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style", "noscript", "svg", "nav", "footer"):
            self._skip = False

    def handle_data(self, data: str) -> None:
        if not self._skip:
            cleaned = data.strip()
            if cleaned:
                self.chunks.append(cleaned + " ")

    def get_text(self) -> str:
        raw = "".join(self.chunks)
        lines = [re.sub(r"\s+", " ", ln).strip() for ln in raw.splitlines()]
        return "\n".join(ln for ln in lines if ln)


def slugify(text: str, max_len: int = 32) -> str:
    norm = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", norm.lower()).strip("-")
    return slug[:max_len].strip("-") or "item"


def detect_language(text: str) -> str:
    lower = f" {text.lower()} "
    fr_hits = sum(
        lower.count(w)
        for w in (" nous ", " vous ", " poste ", " missions ", " profil ", " ingénieur", " compétences", " expérience", " réalité")
    )
    en_hits = sum(
        lower.count(w)
        for w in (" we ", " you ", " role ", " responsibilities ", " requirements ", " engineer", " skills", " experience", " reality")
    )
    return "en" if en_hits > fr_hits else "fr"


def fetch_url_text(url: str, use_playwright: bool = True) -> str:
    """Fetch readable job description text from a URL (Playwright for JS pages, urllib fallback)."""
    if use_playwright:
        try:
            from playwright.sync_api import sync_playwright

            with sync_playwright() as p:
                try:
                    browser = p.chromium.launch(channel="chrome", headless=True)
                except Exception:
                    browser = p.chromium.launch(headless=True)
                page = browser.new_page(
                    user_agent=(
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
                    )
                )
                page.goto(url, wait_until="domcontentloaded", timeout=25000)
                page.wait_for_timeout(2000)
                text = page.evaluate(
                    """() => {
                        const main = document.querySelector('main, article, [role="main"]') || document.body;
                        return main ? main.innerText : '';
                    }"""
                )
                browser.close()
                cleaned = "\n".join(ln.strip() for ln in text.splitlines() if ln.strip())
                if len(cleaned) > 150:
                    return cleaned
        except Exception as exc:
            print(f"[WARN] Playwright fetch échoué ({exc}), fallback HTTP...", file=sys.stderr)

    try:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"},
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw_html = resp.read().decode("utf-8", errors="replace")
        parser = SimpleTextExtractor()
        parser.feed(raw_html)
        return parser.get_text()
    except Exception as exc:
        print(f"[WARN] Impossible de récupérer l'URL ({exc}). Colle le texte dans job.md.", file=sys.stderr)
        return ""


def build_cv_seed(master: dict[str, Any], lang: str, variant: str) -> dict[str, Any]:
    """Assemble a 1-page cv.yaml seed for the requested language and positioning variant."""
    seed = copy.deepcopy(master.get(lang) or master["fr"])
    variant_block = (master.get("variants") or {}).get(variant, {})
    localized_variant = variant_block.get(lang) or variant_block.get("fr") or {}

    if localized_variant.get("title"):
        seed["identity"]["title"] = localized_variant["title"]
    if localized_variant.get("subtitle"):
        seed["identity"]["subtitle"] = localized_variant["subtitle"]
    if localized_variant.get("summary"):
        seed["summary"] = localized_variant["summary"]

    # Apply role_variants from master experiences when available
    master_exps = [e for e in master.get("experiences", []) if e.get("include_by_default", False)]
    role_key = "role_variants_en" if lang == "en" else "role_variants"
    for idx, exp in enumerate(seed.get("experiences", [])):
        if idx < len(master_exps):
            rv = master_exps[idx].get(role_key) or master_exps[idx].get("role_variants") or {}
            if variant in rv:
                exp["role"] = rv[variant]

    return seed


def build_eval_template(company: str, role: str, url: str, lang: str, variant: str) -> str:
    return f"""# Évaluation Career-OPS — {company} | {role}

- **Entreprise :** {company}
- **Poste :** {role}
- **Langue détectée :** `{lang.upper()}`
- **Variante CV initialisée :** `{variant}`
- **Lien :** {url or "—"}
- **Date :** {date.today().isoformat()}

## Grille de Scoring (1 à 5)

| Bloc | Critère | Poids | Note (/5) | Justification |
| :--- | :--- | :---: | :---: | :--- |
| **A** | Adéquation technique (stack & domaine) | 30 % | — | |
| **B** | Missions & périmètre du poste | 20 % | — | |
| **C** | Type d'organisation & culture | 15 % | — | |
| **D** | Localisation & mobilité | 15 % | — | |
| **E** | Séniorité & contrat | 10 % | — | |
| **F** | Potentiel d'évolution & impact | 10 % | — | |
| **TOTAL** | **Score pondéré global** | **100 %** | **— / 5** | **Décision : [GO / SÉLECTIF / PASS]** |

## Points forts à mettre en avant
- 

## Écarts / Risques à adresser
- 

## Plan d'adaptation du CV (faits vérifiés & guardrails uniquement)
- 
"""


def main() -> None:
    parser = argparse.ArgumentParser(description="Crée un dossier de candidature dans applications/.")
    parser.add_argument("--company", required=True, help="Nom de l'entreprise ou du laboratoire")
    parser.add_argument("--role", required=True, help="Intitulé du poste")
    parser.add_argument("--url", default="", help="URL de l'offre")
    parser.add_argument("--location", default="", help="Localisation du poste")
    parser.add_argument("--lang", choices=["fr", "en", "auto"], default="auto", help="Langue du CV (fr/en/auto)")
    parser.add_argument(
        "--variant",
        default=None,
        help="Nom de la variante issue de master/cv_master.yaml (défaut : 1re variante)",
    )
    parser.add_argument("--jd-file", default=None, help="Fichier texte/markdown contenant la fiche de poste")
    parser.add_argument("--no-fetch", action="store_true", help="Ne télécharge pas l'URL automatiquement")
    args = parser.parse_args()

    jd_text = ""
    if args.jd_file:
        jd_text = Path(args.jd_file).read_text(encoding="utf-8")
    elif args.url and not args.no_fetch:
        print(f"[INFO] Extraction de la fiche de poste depuis {args.url} ...")
        jd_text = fetch_url_text(args.url)

    lang = args.lang
    if lang == "auto":
        lang = detect_language(f"{args.role}\n{jd_text}") if jd_text else detect_language(args.role)

    folder_name = f"{date.today().isoformat()}_{slugify(args.company, 24)}_{slugify(args.role, 32)}"
    app_dir = APPS_DIR / folder_name
    app_dir.mkdir(parents=True, exist_ok=True)

    master = yaml.safe_load(MASTER_PATH.read_text(encoding="utf-8"))
    variant = args.variant or next(iter((master.get("variants") or {}).keys()), "default")

    # 1. meta.yaml
    meta: dict[str, Any] = {
        "company": args.company,
        "role": args.role,
        "location": args.location,
        "url": args.url,
        "language": lang,
        "variant": variant,
        "status": "inbox",
        "score": None,
        "created_at": date.today().isoformat(),
        "applied_at": "",
        "notes": "",
    }
    (app_dir / "meta.yaml").write_text(
        yaml.safe_dump(meta, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )

    # 2. job.md
    job_md = (
        f"# {args.role} — {args.company}\n\n"
        f"- **URL :** {args.url or '—'}\n"
        f"- **Localisation :** {args.location or '—'}\n"
        f"- **Langue :** `{lang}` | **Variante :** `{variant}`\n\n"
        f"---\n\n"
        f"{jd_text if jd_text else '<!-- Colle ici la fiche de poste complète -->'}\n"
    )
    (app_dir / "job.md").write_text(job_md, encoding="utf-8")

    # 3. cv.yaml seeded from master/cv_master.yaml
    cv_seed = build_cv_seed(master, lang, variant)
    (app_dir / "cv.yaml").write_text(
        yaml.safe_dump(cv_seed, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )

    # 4. eval.md
    (app_dir / "eval.md").write_text(
        build_eval_template(args.company, args.role, args.url, lang, variant),
        encoding="utf-8",
    )

    print(f"[OK] Candidature initialisée : {app_dir}")
    print(f"     Langue : {lang.upper()} | Variante : {variant} | Fiche de poste : {len(jd_text)} car.")
    tracker.sync_tracker()


if __name__ == "__main__":
    main()
