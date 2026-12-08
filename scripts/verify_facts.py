#!/usr/bin/env python3
"""
Garde-fou anti-hallucination & confidentialité (Career-OPS) :
Vérifie qu'un cv.yaml adapté respecte strictement master/cv_master.yaml et ses règles :
  - Identité & coordonnées canoniques
  - Employeurs, périodes et formations vérifiés
  - Règles de confidentialité & exactitude définies dans verified_facts.experience_guardrails
    et verified_facts.forbidden_cv_patterns
  - Aucun chiffre/métrique inventé par rapport à master/cv_master.yaml

Usage:
    .venv/Scripts/python.exe scripts/verify_facts.py applications/<dossier>/cv.yaml
    .venv/Scripts/python.exe scripts/verify_facts.py cv.yaml --strict
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Any

import yaml

ROOT_DIR = Path(__file__).resolve().parent.parent
MASTER_PATH = ROOT_DIR / "master" / "cv_master.yaml"

NUMBER_TOKEN_RE = re.compile(r"\b\d+(?:[.,]\d+)?%?\b")
YEAR_RE = re.compile(r"\b(?:19|20)\d{2}\b")


def flatten_strings(obj: Any, skip_keys: set[str] | None = None) -> list[str]:
    skip = skip_keys or set()
    if isinstance(obj, str):
        return [obj]
    if isinstance(obj, list):
        out: list[str] = []
        for item in obj:
            out.extend(flatten_strings(item, skip))
        return out
    if isinstance(obj, dict):
        out = []
        for k, v in obj.items():
            if k in skip:
                continue
            out.extend(flatten_strings(v, skip))
        return out
    return []


def collect_allowed_numbers(master: dict[str, Any]) -> set[str]:
    allowed: set[str] = set()
    skip = {
        "photo",
        "phone",
        "context_notes",
        "guardrails",
        "forbidden_cv_patterns",
        "experience_guardrails",
        "meta",
    }
    for section_key in ("verified_facts", "skills", "experiences", "projects", "education", "languages", "fr", "en"):
        text = " ".join(flatten_strings(master.get(section_key, {}), skip_keys=skip))
        allowed.update(NUMBER_TOKEN_RE.findall(text))

    # Remove any explicitly forbidden numeric literals from forbidden_cv_patterns
    facts = master.get("verified_facts", {})
    for rule in facts.get("forbidden_cv_patterns", []):
        for num in NUMBER_TOKEN_RE.findall(str(rule.get("pattern", ""))):
            allowed.discard(num)
    return allowed


def verify_cv(cv_path: Path, master_path: Path = MASTER_PATH) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []

    master = yaml.safe_load(master_path.read_text(encoding="utf-8"))
    cv = yaml.safe_load(cv_path.read_text(encoding="utf-8"))
    facts = master.get("verified_facts", {})

    # 1. Identity verification
    identity = cv.get("identity", {})
    contact = identity.get("contact", {})
    expected_name = str(facts.get("name", "")).strip()
    if expected_name and identity.get("name", "").strip() != expected_name:
        errors.append(f"Nom modifié : '{identity.get('name')}' != '{expected_name}'")
    for field in ("email", "phone", "linkedin"):
        expected = str(facts.get(field, "")).strip()
        actual = str(contact.get(field, "")).strip()
        if expected and actual != expected:
            errors.append(f"Contact.{field} modifié : '{actual}' != '{expected}'")

    # 2. Employers, periods & data-driven experience_guardrails
    verified_employers = facts.get("employers", [])
    exp_guardrails = facts.get("experience_guardrails", [])
    for exp in cv.get("experiences", []):
        org = str(exp.get("organization", ""))
        period = str(exp.get("period", ""))
        exp_text = " ".join([org, str(exp.get("role", "")), period] + [str(b) for b in exp.get("bullets", [])])

        if verified_employers:
            matched_emp = None
            for emp in verified_employers:
                if any(alias.lower() in org.lower() for alias in emp.get("aliases", [])):
                    matched_emp = emp
                    break
            if matched_emp is None:
                errors.append(f"Employeur non vérifié dans cv_master.yaml : '{org}'")
            else:
                period_years = YEAR_RE.findall(period)
                allowed_years = set(str(y) for y in matched_emp.get("years", []))
                for yr in period_years:
                    if yr not in allowed_years:
                        errors.append(
                            f"Année '{yr}' non vérifiée pour '{org}' (autorisées : {sorted(allowed_years)})"
                        )

        # Data-driven scoped guardrails (confidentiality, accuracy rules)
        for rule in exp_guardrails:
            targets = [str(t).lower() for t in rule.get("match_org", ["*"])]
            applies = "*" in targets or any(t in org.lower() for t in targets)
            if not applies:
                continue
            reason = rule.get("reason", "Guardrail expérience violé")
            for pat in rule.get("forbidden_patterns", []):
                if re.search(pat, exp_text, re.IGNORECASE):
                    errors.append(f"Guardrail ({org}) : {reason}")
            for term in rule.get("forbidden_terms", []):
                if re.search(rf"\b{re.escape(str(term))}\b", exp_text, re.IGNORECASE):
                    errors.append(f"Guardrail ({org}) — terme interdit '{term}' : {reason}")

    # 3. Global forbidden patterns from verified_facts.forbidden_cv_patterns
    full_cv_text = " ".join(flatten_strings(cv, skip_keys={"photo", "phone"}))
    for rule in facts.get("forbidden_cv_patterns", []):
        pat = rule.get("pattern", "")
        if pat and re.search(pat, full_cv_text):
            errors.append(f"Guardrail violé ({pat}) : {rule.get('reason', '')}")

    # 4. Education verification
    verified_edus = facts.get("education_institutions", [])
    if verified_edus:
        for edu in cv.get("education", []):
            school = str(edu.get("school", ""))
            degree = str(edu.get("degree", ""))
            period = str(edu.get("period", ""))
            matched_edu = None
            for ve in verified_edus:
                if any(alias.lower() in (school + " " + degree).lower() for alias in ve.get("aliases", [])):
                    matched_edu = ve
                    break
            if matched_edu is None:
                errors.append(f"Établissement non vérifié : '{school}' ({degree})")
            else:
                for yr in YEAR_RE.findall(period):
                    if yr not in set(str(y) for y in matched_edu.get("years", [])):
                        errors.append(f"Année de formation '{yr}' non vérifiée pour '{school}'")

    # 5. Numeric & metric hallucination guard
    allowed_numbers = collect_allowed_numbers(master)
    found_numbers = set(NUMBER_TOKEN_RE.findall(full_cv_text))
    unknown_numbers = sorted(n for n in found_numbers if n not in allowed_numbers)
    if unknown_numbers:
        warnings.append(
            "Chiffres/métriques absents de cv_master.yaml (vérifie qu'ils ne sont pas inventés) : "
            + ", ".join(unknown_numbers)
        )

    # 6. 1-page length sanity checks
    summary_len = len(str(cv.get("summary", "")))
    if summary_len > 380:
        warnings.append(f"Résumé long ({summary_len} car. > 380) : risque de débordement 1 page.")
    total_bullets = sum(len(exp.get("bullets", [])) for exp in cv.get("experiences", []))
    if total_bullets > 10:
        warnings.append(f"{total_bullets} puces d'expérience (> 10) : risque de débordement 1 page.")

    return errors, warnings


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Vérifie les faits et guardrails d'un cv.yaml contre master/cv_master.yaml."
    )
    parser.add_argument("cv_path", help="Chemin du fichier cv.yaml à vérifier")
    parser.add_argument("--master", default=str(MASTER_PATH), help="Chemin du cv_master.yaml")
    parser.add_argument("--strict", action="store_true", help="Échoue aussi en cas d'avertissement")
    args = parser.parse_args()

    cv_path = Path(args.cv_path)
    if not cv_path.is_absolute():
        cv_path = (ROOT_DIR / cv_path).resolve()

    errors, warnings = verify_cv(cv_path, Path(args.master).resolve())

    if not errors and not warnings:
        print(f"[OK] Fact-check & guardrails 100% valides : {cv_path}")
        sys.exit(0)

    for err in errors:
        print(f"[FAIL] {err}", file=sys.stderr)
    for warn in warnings:
        print(f"[WARN] {warn}", file=sys.stderr)

    if errors or (args.strict and warnings):
        sys.exit(1)
    print(f"[OK] Aucune erreur bloquante ({len(warnings)} avertissement(s) à relire).")


if __name__ == "__main__":
    main()
