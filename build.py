#!/usr/bin/env python3
"""
Générateur de CV HTML/CSS -> PDF A4 (1 page stricte, bilingue FR/EN) via Chromium headless (Playwright).

Usage:
    # Compiler le CV racine par défaut (cv.yaml -> CV_<Nom>.pdf)
    .venv/Scripts/python.exe build.py --preview

    # Compiler un dossier de candidature spécifique avec contrôle strict 1 page
    .venv/Scripts/python.exe build.py --app applications/2026-01-15_entreprise_poste --strict --preview

    # Compiler une version dans une langue précise (fr ou en)
    .venv/Scripts/python.exe build.py --yaml applications/my_app/cv.yaml --lang en --strict
"""

from __future__ import annotations

import argparse
import base64
import html
import re
import sys
from pathlib import Path
from typing import Any

import yaml
from playwright.sync_api import sync_playwright

BASE_DIR = Path(__file__).resolve().parent

I18N: dict[str, dict[str, str]] = {
    "fr": {
        "doc_prefix": "CV",
        "skills": "Compétences clés",
        "experiences": "Expériences professionnelles",
        "projects": "Projets techniques",
        "education": "Formation",
        "extra": "Langues &amp; Centres d’intérêt",
        "languages_label": "Langues :",
        "interests_label": "Centres d’intérêt :",
    },
    "en": {
        "doc_prefix": "Resume",
        "skills": "Core Competencies",
        "experiences": "Professional Experience",
        "projects": "Technical Projects",
        "education": "Education",
        "extra": "Languages &amp; Interests",
        "languages_label": "Languages:",
        "interests_label": "Interests:",
    },
}

SVG_ICONS = {
    "location": (
        '<svg class="contact-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
        '<path d="M20 10c0 6-8 12-8 12s-8-6-8-12a8 8 0 0 1 16 0Z"/>'
        '<circle cx="12" cy="10" r="3"/>'
        "</svg>"
    ),
    "phone": (
        '<svg class="contact-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
        '<path d="M22 16.92v3a2 2 0 0 1-2.18 2 19.79 19.79 0 0 1-8.63-3.07 '
        '19.5 19.5 0 0 1-6-6 19.79 19.79 0 0 1-3.07-8.67A2 2 0 0 1 4.11 2h3'
        'a2 2 0 0 1 2 1.72 12.84 12.84 0 0 0 .7 2.81 2 2 0 0 1-.45 2.11L8.09 9.91'
        'a16 16 0 0 0 6 6l1.27-1.27a2 2 0 0 1 2.11-.45 12.84 12.84 0 0 0 2.81.7'
        'A2 2 0 0 1 22 16.92z"/>'
        "</svg>"
    ),
    "email": (
        '<svg class="contact-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
        '<rect width="20" height="16" x="2" y="4" rx="2"/>'
        '<path d="m22 7-8.97 5.7a1.94 1.94 0 0 1-2.06 0L2 7"/>'
        "</svg>"
    ),
    "linkedin": (
        '<svg class="contact-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
        '<path d="M16 8a6 6 0 0 1 6 6v7h-4v-7a2 2 0 0 0-2-2 2 2 0 0 0-2 2v7h-4v-7a6 6 0 0 1 6-6z"/>'
        '<rect width="4" height="12" x="2" y="9"/>'
        '<circle cx="4" cy="4" r="2"/>'
        "</svg>"
    ),
}

BOLD_RE = re.compile(r"\*\*(.+?)\*\*")


def format_inline(text: str) -> str:
    """Escape HTML and convert **bold** markdown spans into <strong>."""
    escaped = html.escape(str(text), quote=True)
    return BOLD_RE.sub(r"<strong>\1</strong>", escaped)


def resolve_photo(photo_value: str | None, search_dirs: list[Path]) -> Path | None:
    """Resolve photo path across candidate dirs, handling .jpg <-> .jpeg mismatches."""
    if not photo_value:
        return None

    stem = Path(photo_value).stem
    for directory in search_dirs:
        candidate = directory / photo_value
        if candidate.exists():
            return candidate
        for ext in (".jpeg", ".jpg", ".png", ".webp"):
            alt = directory / f"{stem}{ext}"
            if alt.exists():
                return alt

    print(f"[WARN] Photo introuvable: {photo_value}", file=sys.stderr)
    return None


def encode_optimized_photo(photo_path: Path, max_dim: int = 420) -> str:
    """Resize large portrait photo cleanly in memory for a sharp, lightweight PDF."""
    try:
        import pymupdf

        src_pix = pymupdf.Pixmap(str(photo_path))
        w, h = src_pix.width, src_pix.height
        scale = min(1.0, max_dim / max(w, h))
        if scale < 1.0:
            tw, th = max(1, int(round(w * scale))), max(1, int(round(h * scale)))
            tmp = pymupdf.open()
            pg = tmp.new_page(width=tw, height=th)
            pg.insert_image(pymupdf.Rect(0, 0, tw, th), filename=str(photo_path))
            out_bytes = pg.get_pixmap(dpi=72).tobytes("jpeg", jpg_quality=92)
            tmp.close()
            b64 = base64.b64encode(out_bytes).decode("ascii")
            return f"data:image/jpeg;base64,{b64}"
    except Exception:
        pass
    return photo_path.resolve().as_uri()


def normalize_tel(phone: str) -> str:
    return re.sub(r"[^\d+]", "", phone)


def normalize_url(url: str) -> str:
    url = url.strip()
    if url.startswith(("http://", "https://")):
        return url
    return f"https://{url}"


def resolve_language(data: dict[str, Any], cli_lang: str | None) -> str:
    lang = (cli_lang or data.get("language") or "fr").strip().lower()
    return "en" if lang.startswith("en") else "fr"


def render_html(data: dict[str, Any], css: str, search_dirs: list[Path], lang: str) -> str:
    labels = I18N[lang]
    identity = data.get("identity", {})
    contact = identity.get("contact", {})

    name = format_inline(identity.get("name", ""))
    title = format_inline(identity.get("title", ""))
    subtitle = format_inline(identity.get("subtitle", ""))
    photo_path = resolve_photo(identity.get("photo"), search_dirs)

    photo_html = ""
    if photo_path:
        photo_src = encode_optimized_photo(photo_path)
        photo_html = (
            f'<div class="photo-wrap">'
            f'<img src="{html.escape(photo_src, quote=True)}" alt="{html.escape(identity.get("name", "Photo"), quote=True)}">'
            f"</div>"
        )

    contact_parts: list[str] = []
    if contact.get("location"):
        contact_parts.append(
            f'<span class="contact-item">{SVG_ICONS["location"]}'
            f'<span>{format_inline(contact["location"])}</span></span>'
        )
    if contact.get("phone"):
        phone_raw = str(contact["phone"])
        contact_parts.append(
            f'<a class="contact-item" href="tel:{html.escape(normalize_tel(phone_raw), quote=True)}">'
            f'{SVG_ICONS["phone"]}<span>{format_inline(phone_raw)}</span></a>'
        )
    if contact.get("email"):
        email_raw = str(contact["email"]).strip()
        contact_parts.append(
            f'<a class="contact-item" href="mailto:{html.escape(email_raw, quote=True)}">'
            f'{SVG_ICONS["email"]}<span>{format_inline(email_raw)}</span></a>'
        )
    if contact.get("linkedin"):
        li_raw = str(contact["linkedin"]).strip()
        contact_parts.append(
            f'<a class="contact-item" href="{html.escape(normalize_url(li_raw), quote=True)}">'
            f'{SVG_ICONS["linkedin"]}<span>{format_inline(li_raw)}</span></a>'
        )

    summary_html = ""
    if data.get("summary"):
        summary_html = f'<p class="summary">{format_inline(data["summary"])}</p>'

    # Skills (2x2 grid)
    skills_cards = []
    for skill in data.get("skills", []):
        skills_cards.append(
            f'<div class="skill-card">'
            f'<div class="skill-category">{format_inline(skill.get("category", ""))}</div>'
            f'<div class="skill-items">{format_inline(skill.get("items", ""))}</div>'
            f"</div>"
        )
    skills_html = (
        f'<section class="section">'
        f'<h2 class="section-title">{labels["skills"]}</h2>'
        f'<div class="skills-grid">{"".join(skills_cards)}</div>'
        f"</section>"
        if skills_cards
        else ""
    )

    # Experiences (1 column)
    exp_items = []
    for exp in data.get("experiences", []):
        bullets_html = "".join(
            f"<li>{format_inline(b)}</li>" for b in exp.get("bullets", [])
        )
        exp_items.append(
            f'<article class="exp-item">'
            f'<div class="exp-header">'
            f'<h3 class="exp-role">{format_inline(exp.get("role", ""))}</h3>'
            f'<span class="exp-period">{format_inline(exp.get("period", ""))}</span>'
            f"</div>"
            f'<div class="exp-org">{format_inline(exp.get("organization", ""))}</div>'
            f'<ul class="exp-bullets">{bullets_html}</ul>'
            f"</article>"
        )
    exp_html = (
        f'<section class="section">'
        f'<h2 class="section-title">{labels["experiences"]}</h2>'
        f'<div class="exp-list">{"".join(exp_items)}</div>'
        f"</section>"
        if exp_items
        else ""
    )

    # Projects (1 column)
    proj_items = []
    for proj in data.get("projects", []):
        proj_items.append(
            f'<article class="project-item">'
            f'<div class="project-header">'
            f'<h3 class="project-name">{format_inline(proj.get("name", ""))}</h3>'
            f'<span class="project-meta">{format_inline(proj.get("meta", ""))}</span>'
            f"</div>"
            f'<p class="project-desc">{format_inline(proj.get("description", ""))}</p>'
            f"</article>"
        )
    proj_html = (
        f'<section class="section">'
        f'<h2 class="section-title">{labels["projects"]}</h2>'
        f'<div class="project-list">{"".join(proj_items)}</div>'
        f"</section>"
        if proj_items
        else ""
    )

    # Education
    edu_items = []
    for edu in data.get("education", []):
        school = edu.get("school", "")
        school_sep = f' &mdash; <span class="edu-school">{format_inline(school)}</span>' if school else ""
        edu_items.append(
            f'<div class="edu-item">'
            f'<div class="edu-main"><span class="edu-degree">{format_inline(edu.get("degree", ""))}</span>{school_sep}</div>'
            f'<span class="edu-period">{format_inline(edu.get("period", ""))}</span>'
            f"</div>"
        )
    edu_html = (
        f'<section class="section">'
        f'<h2 class="section-title">{labels["education"]}</h2>'
        f'{"".join(edu_items)}'
        f"</section>"
        if edu_items
        else ""
    )

    # Languages & Interests
    extra_rows = []
    if data.get("languages"):
        extra_rows.append(
            f'<div class="extra-row">'
            f'<span class="extra-label">{labels["languages_label"]}</span>'
            f'<span class="extra-value">{format_inline(data["languages"])}</span>'
            f"</div>"
        )
    if data.get("interests"):
        extra_rows.append(
            f'<div class="extra-row">'
            f'<span class="extra-label">{labels["interests_label"]}</span>'
            f'<span class="extra-value">{format_inline(data["interests"])}</span>'
            f"</div>"
        )
    extra_html = (
        f'<section class="section">'
        f'<h2 class="section-title">{labels["extra"]}</h2>'
        f'<div class="extra-list">{"".join(extra_rows)}</div>'
        f"</section>"
        if extra_rows
        else ""
    )

    return f"""<!DOCTYPE html>
<html lang="{lang}">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{labels["doc_prefix"]} — {html.escape(identity.get("name", ""), quote=True)}</title>
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@400;500;600;700&display=swap" rel="stylesheet">
  <style>
{css}
  </style>
</head>
<body>
  <main class="page">
    <header class="cv-header">
      <div class="header-top">
        {photo_html}
        <div class="identity-block">
          <h1 class="identity-name">{name}</h1>
          <div class="identity-title">{title}</div>
          <div class="identity-subtitle">{subtitle}</div>
        </div>
      </div>
      <div class="contact-bar">
        {"".join(contact_parts)}
      </div>
    </header>

    {summary_html}
    {skills_html}
    {exp_html}
    {proj_html}

    <div class="bottom-block">
      {edu_html}
      {extra_html}
    </div>
  </main>
</body>
</html>
"""


def compile_pdf(html_path: Path, pdf_path: Path) -> dict[str, Any]:
    """Compile HTML to A4 PDF using Chromium headless via Playwright."""
    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(channel="chrome", headless=True)
        except Exception:
            browser = p.chromium.launch(headless=True)

        page = browser.new_page(viewport={"width": 794, "height": 1123})
        page.goto(html_path.resolve().as_uri(), wait_until="networkidle")
        page.evaluate("() => document.fonts.ready")

        metrics = page.evaluate(
            """() => {
                const el = document.querySelector('.page');
                const lastChild = el.lastElementChild;
                const elRect = el.getBoundingClientRect();
                const lastRect = lastChild.getBoundingClientRect();
                const style = getComputedStyle(el);
                const padBottom = parseFloat(style.paddingBottom);
                const padTop = parseFloat(style.paddingTop);
                const innerHeight = elRect.height - padTop - padBottom;
                const usedHeight = lastRect.bottom - (elRect.top + padTop);
                const contactBar = document.querySelector('.contact-bar');
                const loadedFonts = Array.from(document.fonts)
                    .filter(f => f.status === 'loaded')
                    .map(f => `${f.family}:${f.weight}`);
                return {
                    pageHeight: elRect.height,
                    scrollHeight: el.scrollHeight,
                    overflowPx: Math.max(0, Math.round(el.scrollHeight - el.clientHeight)),
                    innerHeight,
                    usedHeight,
                    fillRatio: +(usedHeight / innerHeight * 100).toFixed(1),
                    contactBarOverflow: contactBar ? Math.max(0, Math.round(contactBar.scrollWidth - contactBar.clientWidth)) : 0,
                    contactBarHeight: contactBar ? contactBar.getBoundingClientRect().height : 0,
                    loadedFonts: [...new Set(loadedFonts)],
                };
            }"""
        )

        page.pdf(
            path=str(pdf_path),
            format="A4",
            print_background=True,
            prefer_css_page_size=True,
            margin={"top": "0mm", "right": "0mm", "bottom": "0mm", "left": "0mm"},
        )
        browser.close()
    return metrics


def inspect_pdf(pdf_path: Path, png_path: Path | None = None, dpi: int = 200) -> dict[str, Any]:
    """Inspect generated PDF (page count, links, selectable text) and optionally render PNG."""
    import pymupdf

    doc = pymupdf.open(str(pdf_path))
    page_count = len(doc)
    first_page = doc[0]
    links = [lnk.get("uri") for lnk in first_page.get_links() if lnk.get("uri")]
    text_len = len(first_page.get_text("text").strip())

    if png_path is not None:
        pix = first_page.get_pixmap(dpi=dpi)
        pix.save(str(png_path))

    doc.close()

    return {
        "page_count": page_count,
        "links": links,
        "text_length": text_len,
        "pdf_size_kb": round(pdf_path.stat().st_size / 1024, 1),
    }


def sanitize_filename_part(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9]+", "_", value.strip()).strip("_")
    return cleaned[:40] if cleaned else ""


def main() -> None:
    parser = argparse.ArgumentParser(description="Compile cv.yaml into HTML and 1-page A4 PDF (FR/EN).")
    parser.add_argument("--app", dest="app_dir", default=None, help="Dossier de candidature (contenant cv.yaml)")
    parser.add_argument("--yaml", dest="yaml_path", default=None, help="Chemin du fichier YAML")
    parser.add_argument("--css", dest="css_path", default="style.css", help="Chemin du fichier CSS")
    parser.add_argument("--html", dest="html_path", default=None, help="Chemin du HTML généré")
    parser.add_argument("--output", dest="pdf_path", default=None, help="Chemin du PDF généré")
    parser.add_argument("--lang", choices=["fr", "en"], default=None, help="Force la langue (fr ou en)")
    parser.add_argument(
        "--preview",
        action="store_true",
        help="Convertit aussi le PDF en image PNG (preview.png) pour inspection visuelle",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Retourne un code d'erreur si overflow > 0 ou nombre de pages != 1",
    )
    args = parser.parse_args()

    css_path = (BASE_DIR / args.css_path).resolve()

    if args.app_dir:
        app_path = Path(args.app_dir)
        if not app_path.is_absolute():
            app_path = (BASE_DIR / app_path).resolve()
        yaml_path = Path(args.yaml_path).resolve() if args.yaml_path else (app_path / "cv.yaml")
        html_path = Path(args.html_path).resolve() if args.html_path else (app_path / "cv.html")
        png_path = app_path / "preview.png"
        search_dirs = [app_path, BASE_DIR]
    else:
        app_path = None
        yaml_path = (BASE_DIR / (args.yaml_path or "cv.yaml")).resolve()
        html_path = (BASE_DIR / (args.html_path or "cv.html")).resolve()
        png_path = BASE_DIR / "preview.png"
        search_dirs = [yaml_path.parent, BASE_DIR]

    with yaml_path.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f)

    # Derive clean output filename dynamically from identity.name (e.g. CV_Prenom_NOM.pdf)
    name_tag = sanitize_filename_part(str((data.get("identity") or {}).get("name", ""))) or "Resume"
    if args.app_dir and app_path is not None:
        default_pdf_name = f"CV_{name_tag}.pdf"
        meta_path = app_path / "meta.yaml"
        if meta_path.exists():
            try:
                meta = yaml.safe_load(meta_path.read_text(encoding="utf-8")) or {}
                company_tag = sanitize_filename_part(str(meta.get("company", "")))
                if company_tag:
                    default_pdf_name = f"CV_{name_tag}_{company_tag}.pdf"
            except Exception:
                pass
        pdf_path = Path(args.pdf_path).resolve() if args.pdf_path else (app_path / default_pdf_name)
    else:
        pdf_path = (BASE_DIR / (args.pdf_path or f"CV_{name_tag}.pdf")).resolve()

    lang = resolve_language(data, args.lang)
    css = css_path.read_text(encoding="utf-8")
    rendered_html = render_html(data, css, search_dirs, lang)
    html_path.write_text(rendered_html, encoding="utf-8")
    print(f"[OK] HTML généré ({lang.upper()}) : {html_path}")

    metrics = compile_pdf(html_path, pdf_path)
    pdf_info = inspect_pdf(pdf_path, png_path if args.preview else None)

    print(f"[OK] PDF généré  : {pdf_path}")
    print(
        f"     Remplissage vertical : {metrics['fillRatio']}% "
        f"(overflow: {metrics['overflowPx']} px, barre contact overflow: {metrics['contactBarOverflow']} px)"
    )
    print(f"     Polices chargées     : {', '.join(metrics['loadedFonts']) or 'fallback système'}")
    print(
        f"     Pages: {pdf_info['page_count']} | Taille: {pdf_info['pdf_size_kb']} Ko | "
        f"Texte sélectionnable: {pdf_info['text_length']} car. | Liens: {len(pdf_info['links'])}"
    )
    if args.preview:
        print(f"[OK] Aperçu PNG  : {png_path}")
        for uri in pdf_info["links"]:
            print(f"       -> {uri}")

    errors: list[str] = []
    if metrics["overflowPx"] > 0:
        errors.append(f"Débordement vertical détecté ({metrics['overflowPx']} px).")
    if metrics["contactBarOverflow"] > 0:
        errors.append(f"Débordement barre de contact détecté ({metrics['contactBarOverflow']} px).")
    if pdf_info["page_count"] != 1:
        errors.append(f"Le PDF fait {pdf_info['page_count']} pages au lieu de 1.")

    if errors:
        for err in errors:
            print(f"[WARN] {err}", file=sys.stderr)
        if args.strict:
            sys.exit(1)


if __name__ == "__main__":
    main()
