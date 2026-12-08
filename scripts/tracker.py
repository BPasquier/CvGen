#!/usr/bin/env python3
"""
Synchronise le tableau de bord des candidatures (tracker.md + tracker.csv)
à partir des dossiers applications/*/meta.yaml.

Usage:
    # Reconstruire tracker.md et tracker.csv
    .venv/Scripts/python.exe scripts/tracker.py sync

    # Mettre à jour le statut ou le score d'une candidature
    .venv/Scripts/python.exe scripts/tracker.py update applications/2026-12-08_cea_vision3d --status applied --score 4.4 --note "Candidature envoyée"
"""

from __future__ import annotations

import argparse
import csv
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any

import yaml

ROOT_DIR = Path(__file__).resolve().parent.parent
APPS_DIR = ROOT_DIR / "applications"
TRACKER_MD = ROOT_DIR / "tracker.md"
TRACKER_CSV = ROOT_DIR / "tracker.csv"

VALID_STATUSES = [
    "inbox",
    "evaluated",
    "tailored",
    "ready",
    "applied",
    "interview",
    "offer",
    "rejected",
    "skipped",
    "archived",
]


def load_applications() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if not APPS_DIR.exists():
        return rows

    for app_dir in sorted(APPS_DIR.iterdir(), reverse=True):
        if not app_dir.is_dir() or app_dir.name.startswith("_"):
            continue
        meta_path = app_dir / "meta.yaml"
        if not meta_path.exists():
            continue
        meta = yaml.safe_load(meta_path.read_text(encoding="utf-8")) or {}
        pdfs = sorted(app_dir.glob("CV_*.pdf"))
        pdf_rel = f"applications/{app_dir.name}/{pdfs[0].name}" if pdfs else ""
        rows.append(
            {
                "folder": app_dir.name,
                "created_at": str(meta.get("created_at", "")),
                "company": str(meta.get("company", app_dir.name)),
                "role": str(meta.get("role", "")),
                "location": str(meta.get("location", "")),
                "language": str(meta.get("language", "fr")).upper(),
                "score": meta.get("score"),
                "status": str(meta.get("status", "inbox")),
                "applied_at": str(meta.get("applied_at", "")),
                "url": str(meta.get("url", "")),
                "pdf": pdf_rel,
                "has_eval": (app_dir / "eval.md").exists(),
                "has_cover": (app_dir / "cover.md").exists(),
                "has_prep": (app_dir / "prep.md").exists(),
                "notes": str(meta.get("notes", "")),
            }
        )
    return rows


def sync_tracker() -> list[dict[str, Any]]:
    rows = load_applications()

    # Write CSV
    fieldnames = [
        "created_at",
        "company",
        "role",
        "location",
        "language",
        "score",
        "status",
        "applied_at",
        "url",
        "pdf",
        "notes",
        "folder",
    ]
    with TRACKER_CSV.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for r in rows:
            writer.writerow({k: ("" if r.get(k) is None else r.get(k)) for k in fieldnames})

    # Write Markdown dashboard
    counts = Counter(r["status"] for r in rows)
    lines = [
        "# Suivi des Candidatures — Career-OPS (`CvGen`)",
        "",
        f"*Dernière mise à jour : {date.today().isoformat()} — Total : **{len(rows)}** candidature(s)*",
        "",
    ]
    if counts:
        summary_bits = " • ".join(f"**{st}** : {cnt}" for st, cnt in counts.most_common())
        lines.extend([summary_bits, ""])

    lines.extend(
        [
            "| Date | Entreprise | Poste | Lang | Score | Statut | Artefacts | Notes |",
            "| :--- | :--- | :--- | :---: | :---: | :--- | :--- | :--- |",
        ]
    )

    if not rows:
        lines.append("| — | *Aucune candidature pour le moment* | Utilise `scripts/new_app.py` | — | — | — | — | — |")
    else:
        for r in rows:
            score_str = f"**{r['score']}/5**" if r["score"] is not None else "—"
            company_cell = f"[{r['company']}]({r['url']})" if r["url"] else r["company"]
            artefacts: list[str] = []
            if r["pdf"]:
                artefacts.append(f"[PDF]({r['pdf']})")
            if r["has_eval"]:
                artefacts.append(f"[Eval](applications/{r['folder']}/eval.md)")
            if r["has_cover"]:
                artefacts.append(f"[Lettre](applications/{r['folder']}/cover.md)")
            if r["has_prep"]:
                artefacts.append(f"[Entretien](applications/{r['folder']}/prep.md)")
            art_str = " · ".join(artefacts) if artefacts else "—"
            notes_clean = r["notes"].replace("|", "/").replace("\n", " ")
            lines.append(
                f"| {r['created_at']} | {company_cell} | {r['role']} | {r['language']} | "
                f"{score_str} | `{r['status']}` | {art_str} | {notes_clean} |"
            )

    TRACKER_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"[OK] Tracker synchronisé : {TRACKER_MD} ({len(rows)} entrée(s))")
    return rows


def update_app(args: argparse.Namespace) -> None:
    app_path = Path(args.app_dir)
    if not app_path.is_absolute():
        app_path = (ROOT_DIR / app_path).resolve()
    meta_path = app_path / "meta.yaml"
    if not meta_path.exists():
        raise FileNotFoundError(f"meta.yaml introuvable dans {app_path}")

    meta = yaml.safe_load(meta_path.read_text(encoding="utf-8")) or {}
    if args.status:
        meta["status"] = args.status
        if args.status == "applied" and not meta.get("applied_at"):
            meta["applied_at"] = date.today().isoformat()
    if args.score is not None:
        meta["score"] = round(float(args.score), 2)
    if args.note is not None:
        meta["notes"] = args.note
    if args.location is not None:
        meta["location"] = args.location

    meta_path.write_text(
        yaml.safe_dump(meta, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    print(f"[OK] Mis à jour : {meta_path}")
    sync_tracker()


def main() -> None:
    parser = argparse.ArgumentParser(description="Gestion du tracker de candidatures.")
    sub = parser.add_subparsers(dest="cmd")

    sub.add_parser("sync", help="Reconstruit tracker.md et tracker.csv")

    upd = sub.add_parser("update", help="Met à jour une candidature")
    upd.add_argument("app_dir", help="Chemin du dossier applications/<...>")
    upd.add_argument("--status", choices=VALID_STATUSES, default=None)
    upd.add_argument("--score", type=float, default=None)
    upd.add_argument("--note", default=None)
    upd.add_argument("--location", default=None)

    args = parser.parse_args()
    if args.cmd == "update":
        update_app(args)
    else:
        sync_tracker()


if __name__ == "__main__":
    main()
