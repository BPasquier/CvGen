#!/usr/bin/env python3
"""
Assistant d'initialisation rapide pour un nouvel utilisateur de CvGen.

Génère automatiquement les fichiers personnels (tous ignorés par .gitignore) :
  - cv.yaml
  - master/cv_master.yaml
  - master/profile.yaml
  - master/portals.yaml

Usage:
    # Mode interactif guidé (recommandé au premier démarrage)
    python scripts/init_profile.py

    # Mode rapide sans questions (copie les templates d'exemple prêts à éditer)
    python scripts/init_profile.py --from-examples

    # Forcer l'écrasement de fichiers existants
    python scripts/init_profile.py --force
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path
from typing import Any

import yaml

ROOT_DIR = Path(__file__).resolve().parent.parent
MASTER_DIR = ROOT_DIR / "master"

PAIRS = [
    (ROOT_DIR / "cv.example.yaml", ROOT_DIR / "cv.yaml"),
    (MASTER_DIR / "cv_master.example.yaml", MASTER_DIR / "cv_master.yaml"),
    (MASTER_DIR / "profile.example.yaml", MASTER_DIR / "profile.yaml"),
    (MASTER_DIR / "portals.example.yaml", MASTER_DIR / "portals.yaml"),
]


def ask(prompt: str, default: str = "") -> str:
    suffix = f" [{default}]" if default else ""
    try:
        ans = input(f"{prompt}{suffix} : ").strip()
    except EOFError:
        return default
    return ans or default


def ask_list(prompt: str, default_items: list[str]) -> list[str]:
    default_str = ", ".join(default_items)
    raw = ask(prompt + " (séparés par virgules)", default_str)
    items = [x.strip() for x in raw.split(",") if x.strip()]
    return items or default_items


def copy_from_examples(force: bool) -> None:
    for src, dst in PAIRS:
        if dst.exists() and not force:
            print(f"[SKIP] Déjà existant (utilise --force pour écraser) : {dst.relative_to(ROOT_DIR)}")
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        print(f"[OK] Créé : {dst.relative_to(ROOT_DIR)}")


def run_interactive(force: bool) -> None:
    existing = [dst for _, dst in PAIRS if dst.exists()]
    if existing and not force:
        print("Les fichiers personnels suivants existent déjà :")
        for p in existing:
            print(f"  - {p.relative_to(ROOT_DIR)}")
        print("Pour éviter tout écrasement accidentel, relance avec --force si tu veux les régénérer.")
        sys.exit(0)

    print("=" * 68)
    print("  CvGen / Career-OPS — Initialisation de ton profil personnel")
    print("  (Tous les fichiers générés sont ignorés par .gitignore)")
    print("=" * 68)

    name = ask("Prénom et NOM", "Alex MARTIN")
    title = ask("Titre professionnel principal", "Ingénieur Logiciel & Systèmes")
    subtitle = ask("Sous-titre / 3 spécialités", "Python / C++ • Architecture • Gestion de Projet")
    location = ask("Ville / Mobilité affichée sur le CV", "Paris, France (Mobilité France)")
    phone = ask("Téléphone", "+33 6 00 00 00 00")
    email = ask("E-mail", "prenom.nom@example.com")
    linkedin = ask("LinkedIn (sans https://)", "linkedin.com/in/prenom-nom")
    photo = ask("Nom du fichier photo à la racine (laisser vide si sans photo)", "photo.jpeg")

    print("\n--- Ciblage veille d'offres ---")
    country = ask("Zone géographique par défaut (france / francophone / eu / all)", "france").lower()
    contracts = ask_list("Types de contrats souhaités", ["cdi", "cdd"])
    target_roles = ask_list("Postes cibles", [title, "Chef de Projet IT"])
    keywords = ask_list(
        "Mots-clés de veille principaux",
        ["python", "c++", "backend", "chef de projet", "project manager"],
    )

    # 1. Generate cv.yaml from cv.example.yaml
    cv_data: dict[str, Any] = yaml.safe_load((ROOT_DIR / "cv.example.yaml").read_text(encoding="utf-8"))
    cv_data["identity"]["name"] = name
    cv_data["identity"]["title"] = title
    cv_data["identity"]["subtitle"] = subtitle
    if photo:
        cv_data["identity"]["photo"] = photo
    else:
        cv_data["identity"].pop("photo", None)
    cv_data["identity"]["contact"].update(
        {"location": location, "phone": phone, "email": email, "linkedin": linkedin}
    )

    cv_dst = ROOT_DIR / "cv.yaml"
    cv_dst.write_text(yaml.safe_dump(cv_data, sort_keys=False, allow_unicode=True), encoding="utf-8")
    print(f"\n[OK] Généré : {cv_dst.relative_to(ROOT_DIR)}")

    # 2. Generate master/cv_master.yaml from template
    master_data: dict[str, Any] = yaml.safe_load(
        (MASTER_DIR / "cv_master.example.yaml").read_text(encoding="utf-8")
    )
    master_data["meta"]["owner"] = name
    master_data["identity"]["name"] = name
    master_data["identity"]["photo"] = photo
    master_data["identity"]["contact"].update(
        {"location": location, "phone": phone, "email": email, "linkedin": linkedin}
    )
    master_data["verified_facts"].update(
        {"name": name, "email": email, "phone": phone, "linkedin": linkedin, "photo": photo}
    )
    for lang_key in ("fr", "en"):
        if lang_key in master_data:
            master_data[lang_key]["identity"]["name"] = name
            master_data[lang_key]["identity"]["title"] = title
            master_data[lang_key]["identity"]["subtitle"] = subtitle
            master_data[lang_key]["identity"]["photo"] = photo
            master_data[lang_key]["identity"]["contact"].update(
                {"location": location, "phone": phone, "email": email, "linkedin": linkedin}
            )
    if "primary" in (master_data.get("variants") or {}):
        master_data["variants"]["primary"]["fr"]["title"] = title
        master_data["variants"]["primary"]["fr"]["subtitle"] = subtitle

    master_dst = MASTER_DIR / "cv_master.yaml"
    master_dst.write_text(yaml.safe_dump(master_data, sort_keys=False, allow_unicode=True), encoding="utf-8")
    print(f"[OK] Généré : {master_dst.relative_to(ROOT_DIR)}")

    # 3. Generate master/profile.yaml
    profile_data: dict[str, Any] = yaml.safe_load(
        (MASTER_DIR / "profile.example.yaml").read_text(encoding="utf-8")
    )
    profile_data["candidate"]["name"] = name
    profile_data["candidate"]["current_location"] = location
    profile_data["targeting"]["target_roles"] = target_roles
    profile_data["scanner_filters"]["defaults"]["country"] = country
    profile_data["scanner_filters"]["defaults"]["contracts"] = [c.lower() for c in contracts]
    profile_data["scanner_filters"]["include_keywords"] = [k.lower() for k in keywords]

    profile_dst = MASTER_DIR / "profile.yaml"
    profile_dst.write_text(yaml.safe_dump(profile_data, sort_keys=False, allow_unicode=True), encoding="utf-8")
    print(f"[OK] Généré : {profile_dst.relative_to(ROOT_DIR)}")

    # 4. Copy master/portals.yaml
    portals_dst = MASTER_DIR / "portals.yaml"
    shutil.copyfile(MASTER_DIR / "portals.example.yaml", portals_dst)
    print(f"[OK] Généré : {portals_dst.relative_to(ROOT_DIR)}")

    print("\nProchaines étapes :")
    print("  1. Complète tes expériences, compétences et formations dans cv.yaml et master/cv_master.yaml.")
    if photo:
        print(f"  2. Dépose ta photo portrait sous le nom '{photo}' à la racine du projet (optionnel).")
    print("  3. Compile ton premier CV 1 page A4 :")
    print("       python build.py --strict --preview")


def main() -> None:
    parser = argparse.ArgumentParser(description="Initialise les fichiers YAML personnels de CvGen.")
    parser.add_argument(
        "--from-examples",
        action="store_true",
        help="Copie directement les fichiers *.example.yaml sans mode interactif",
    )
    parser.add_argument("--force", action="store_true", help="Écrase les fichiers personnels déjà existants")
    args = parser.parse_args()

    if args.from_examples:
        copy_from_examples(force=args.force)
    else:
        run_interactive(force=args.force)


if __name__ == "__main__":
    main()
