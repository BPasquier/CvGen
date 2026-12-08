#!/usr/bin/env python3
"""
Veille étendue Career-OPS (marché R&D FR / Francophone / EU) avec filtres :
  - Pays / Zone : --country france|francophone|france_lux|eu|all
  - Ville       : --location "paris,saclay,metz"
  - Langue      : --lang fr|en|all
  - Contrat     : --contract cdi,cdd|cdi|all (exclut Stage/Alternance/Thèse/Post-doc par défaut)

Vérifie automatiquement le type de contrat dans les cartes de listing ET sur la fiche
détaillée des offres présélectionnées afin d'éliminer les stages cachés (sans "stage" dans le titre).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

ROOT_DIR = Path(__file__).resolve().parent.parent
PORTALS_PATH = ROOT_DIR / "master" / "portals.yaml"
PROFILE_PATH = ROOT_DIR / "master" / "profile.yaml"
INBOX_DIR = ROOT_DIR / "inbox"
SEEN_PATH = INBOX_DIR / "seen.json"

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

FR_ACCENT_RE = re.compile(r"[éèêëàâçôîïùûüœæ]", re.IGNORECASE)
FR_TITLE_WORDS = (
    "ingénieur",
    "ingenieur",
    "développeur",
    "developpeur",
    "chercheur",
    "réalité",
    "realite",
    "robotique",
    "embarqué",
    "embarque",
    "systèmes",
    "systemes",
    "chef de projet",
    "études",
    "etudes",
    "responsable",
    "h/f",
    "f/h",
    "cdi",
    "cdd",
    "offre",
)
EN_TITLE_WORDS = (
    "engineer",
    "developer",
    "scientist",
    "researcher",
    "manager",
    "robotics",
    "software",
    "embedded",
    "senior",
    "staff",
    "lead",
    "intern",
    "full-time",
)

FOREIGN_URL_OR_LOC_RE = re.compile(
    r"(/etats-unis/|/usa/|/united-states/|united states|california|texas|massachusetts|washington,\s*dc|virginia|new york|seattle|austin|boston|costa mesa)",
    re.IGNORECASE,
)

# Explicit contract label patterns (highest priority)
LABELED_CONTRACT_RE = re.compile(
    r"(?:type\s+de\s+contrat|contrat|contract\s+type|employment\s+type|nature\s+du\s+contrat)\s*[:\-]?\s*"
    r"(cdi|cdd|stage|stagiaire|alternance|apprentissage|professionnalisation|thèse|these|doctorat|post-?doc(?:toral)?|v\.?i\.?e\.?|permanent|full[- ]time|fixed[- ]term|internship|apprenticeship|phd|freelance)",
    re.IGNORECASE,
)

CONTRACT_DISPLAY = {
    "cdi": "CDI",
    "cdd": "CDD",
    "stage": "Stage",
    "alternance": "Alternance",
    "these": "Thèse/PhD",
    "postdoc": "Post-doc",
    "vie": "VIE",
    "freelance": "Freelance",
    "inconnu": "Inconnu",
}


def http_get_json(url: str, timeout: int = 15) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def http_get_text(url: str, timeout: int = 15) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def contains_term(text: str, term: str) -> bool:
    """Word-boundary match so 'unity' never matches 'Community' and 'pose' never matches 'Déposer'."""
    escaped = re.escape(term.strip())
    return bool(re.search(rf"(?<![A-Za-zÀ-ÖØ-öø-ÿ0-9]){escaped}(?![A-Za-zÀ-ÖØ-öø-ÿ0-9])", text, re.IGNORECASE))


def detect_lead_lang(title: str, snippet: str = "") -> str:
    text = f"{title} {snippet}".lower()
    fr_score = sum(2 for w in FR_TITLE_WORDS if w in text) + (2 if FR_ACCENT_RE.search(title) else 0)
    en_score = sum(2 for w in EN_TITLE_WORDS if w in text)
    if fr_score > en_score:
        return "fr"
    if en_score > fr_score:
        return "en"
    return "fr" if FR_ACCENT_RE.search(text) else "en"


def normalize_contract_token(raw: str) -> str:
    t = raw.lower().strip()
    if any(k in t for k in ("stage", "stagiaire", "intern")):
        return "stage"
    if any(k in t for k in ("alternan", "apprenti", "professionnalisation")):
        return "alternance"
    if any(k in t for k in ("post-doc", "postdoc", "post-doctoral")):
        return "postdoc"
    if any(k in t for k in ("thèse", "these", "doctor", "phd")):
        return "these"
    if re.search(r"\bv\.?i\.?e\.?\b", t):
        return "vie"
    if "freelance" in t:
        return "freelance"
    if any(k in t for k in ("cdd", "fixed-term", "fixed term", "temporaire", "contractuel")):
        return "cdd"
    if any(k in t for k in ("cdi", "permanent", "indéterminée", "indeterminee", "full-time", "full time", "full_time")):
        return "cdi"
    return "inconnu"


def infer_contract_from_text(text: str) -> str:
    """Detect contract type from listing card text or full job page text."""
    if not text:
        return "inconnu"

    # 1. Explicit labeled field (e.g. "Type de contrat : Stage", "Type de contrat : CDD")
    m = LABELED_CONTRACT_RE.search(text)
    if m:
        return normalize_contract_token(m.group(1))

    # 2. High-confidence phrases (check student/non-permanent signals first so internships never slip through!)
    if re.search(
        r"\b(convention de stage|gratification de stage|offre de stage|stage de fin d['’][ée]tudes|stage\s*\d+\s*mois|the internship|this internship|internship opportunity|stagiaire)\b",
        text,
        re.IGNORECASE,
    ):
        return "stage"
    if re.search(
        r"\b(contrat d['’]apprentissage|contrat de professionnalisation|en alternance|alternance|apprenticeship)\b",
        text,
        re.IGNORECASE,
    ):
        return "alternance"
    if re.search(r"\b(post-?doctoral|post-?doc)\b", text, re.IGNORECASE):
        return "postdoc"
    if re.search(r"\b(sujet de th[èe]se|contrat doctoral|phd position|phd student|doctorant)\b", text, re.IGNORECASE):
        return "these"
    if re.search(r"\b(contrat à durée déterminée|cdd|fixed-term contract|ingénieur scientifique contractuel)\b", text, re.IGNORECASE):
        return "cdd"
    if re.search(r"\b(contrat à durée indéterminée|cdi|permanent contract|full[- ]time)\b", text, re.IGNORECASE):
        return "cdi"
    if re.search(r"\bstage\b", text, re.IGNORECASE):
        return "stage"

    return "inconnu"


def extract_city_from_card(card_text: str, fallback: str) -> str:
    m = re.search(r"Ville\s*:\s*([A-Za-zÀ-ÖØ-öø-ÿ\-' ]{2,40}?)(?:\s+(?:Équipe|Date|Type|Référence|$))", card_text)
    if m:
        return m.group(1).strip()
    return fallback


def scan_greenhouse(src: dict[str, Any]) -> list[dict[str, Any]]:
    token = src["token"]
    data = http_get_json(f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs")
    leads = []
    for job in data.get("jobs", []):
        loc = (job.get("location") or {}).get("name", src.get("location_hint", ""))
        title = job.get("title", "").strip()
        leads.append(
            {
                "source": src["name"],
                "category": src.get("category", ""),
                "title": title,
                "location": loc,
                "url": job.get("absolute_url", ""),
                "snippet": "",
                "card_text": title,
                "contract": infer_contract_from_text(title) if infer_contract_from_text(title) != "inconnu" else "cdi",
            }
        )
    return leads


def scan_lever(src: dict[str, Any]) -> list[dict[str, Any]]:
    token = src["token"]
    data = http_get_json(f"https://api.lever.co/v0/postings/{token}?mode=json")
    leads = []
    for job in data if isinstance(data, list) else []:
        cats = job.get("categories") or {}
        commitment = cats.get("commitment", "")
        title = job.get("text", "").strip()
        leads.append(
            {
                "source": src["name"],
                "category": src.get("category", ""),
                "title": title,
                "location": cats.get("location", src.get("location_hint", "")),
                "url": job.get("hostedUrl", ""),
                "snippet": cats.get("team", ""),
                "card_text": f"{title} {commitment}",
                "contract": normalize_contract_token(f"{title} {commitment}"),
            }
        )
    return leads


def scan_ashby(src: dict[str, Any]) -> list[dict[str, Any]]:
    token = src["token"]
    data = http_get_json(f"https://api.ashbyhq.com/posting-api/job-board/{token}")
    leads = []
    for job in data.get("jobs", []):
        emp_type = str(job.get("employmentType", ""))
        title = job.get("title", "").strip()
        leads.append(
            {
                "source": src["name"],
                "category": src.get("category", ""),
                "title": title,
                "location": job.get("location", src.get("location_hint", "")),
                "url": job.get("jobUrl", ""),
                "snippet": job.get("department", ""),
                "card_text": f"{title} {emp_type}",
                "contract": normalize_contract_token(f"{title} {emp_type}"),
            }
        )
    return leads


def scan_smartrecruiters(src: dict[str, Any]) -> list[dict[str, Any]]:
    token = src["token"]
    data = http_get_json(f"https://api.smartrecruiters.com/v1/companies/{token}/postings?limit=100")
    leads = []
    for job in data.get("content", []):
        loc_obj = job.get("location") or {}
        loc = ", ".join(x for x in (loc_obj.get("city"), loc_obj.get("country")) if x)
        posting_id = job.get("id", "")
        url = f"https://jobs.smartrecruiters.com/{token}/{posting_id}" if posting_id else ""
        emp_type = (job.get("typeOfEmployment") or {}).get("label", "")
        title = job.get("name", "").strip()
        leads.append(
            {
                "source": src["name"],
                "category": src.get("category", ""),
                "title": title,
                "location": loc or src.get("location_hint", ""),
                "url": url,
                "snippet": (job.get("department") or {}).get("label", ""),
                "card_text": f"{title} {emp_type}",
                "contract": normalize_contract_token(f"{title} {emp_type}"),
            }
        )
    return leads


def scan_rss(src: dict[str, Any]) -> list[dict[str, Any]]:
    xml_text = http_get_text(src["url"])
    root = ET.fromstring(xml_text)
    leads = []
    items = root.findall(".//item") or root.findall(".//{http://www.w3.org/2005/Atom}entry")
    for item in items:
        title = (item.findtext("title") or item.findtext("{http://www.w3.org/2005/Atom}title") or "").strip()
        link = (item.findtext("link") or "").strip()
        if not link:
            link_el = item.find("{http://www.w3.org/2005/Atom}link")
            if link_el is not None:
                link = link_el.attrib.get("href", "")
        desc = re.sub(
            r"<[^>]+>",
            " ",
            (item.findtext("description") or item.findtext("{http://www.w3.org/2005/Atom}summary") or "").strip(),
        )[:250]
        leads.append(
            {
                "source": src["name"],
                "category": src.get("category", ""),
                "title": title,
                "location": src.get("location_hint", ""),
                "url": link,
                "snippet": desc,
                "card_text": f"{title} {desc}",
                "contract": infer_contract_from_text(f"{title} {desc}"),
            }
        )
    return leads


def scan_playwright_sources(sources: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    """Scan JS-rendered FR/EU career portals politely using Playwright headless."""
    from playwright.sync_api import sync_playwright

    all_leads: list[dict[str, Any]] = []
    status_log: list[str] = []

    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(channel="chrome", headless=True)
        except Exception:
            browser = p.chromium.launch(headless=True)

        context = browser.new_context(user_agent=USER_AGENT, locale="fr-FR")

        for src in sources:
            url = src["url"]
            page = context.new_page()
            try:
                resp = page.goto(url, wait_until="domcontentloaded", timeout=22000)
                page.wait_for_timeout(2200)
                page_title = page.title() or ""
                body_sample = (page.inner_text("body")[:500] if page.locator("body").count() else "").lower()

                if (resp and resp.status in (403, 429)) or any(
                    gate in body_sample for gate in ("captcha", "verify you are human", "cloudflare", "access denied")
                ):
                    msg = f"[SKIP] {src['name']} : accès protégé/anti-bot ({resp.status if resp else 'gate'})"
                    print(msg)
                    status_log.append(msg)
                    continue

                raw_links = page.evaluate(
                    """() => {
                        const links = Array.from(document.querySelectorAll('a[href]'));
                        const out = [];
                        for (const a of links) {
                            const href = a.href || '';
                            const text = (a.innerText || a.getAttribute('aria-label') || '').replace(/\\s+/g, ' ').trim();
                            if (!href.startsWith('http') || text.length < 12 || text.length > 180) continue;
                            let el = a;
                            for (let i = 0; i < 4 && el.parentElement; i++) {
                                el = el.parentElement;
                                if (['TR', 'LI', 'ARTICLE'].includes(el.tagName) || (el.className && /offer|job|card|item|result/i.test(String(el.className)))) {
                                    break;
                                }
                            }
                            const card = (el.innerText || text).replace(/\\s+/g, ' ').trim().slice(0, 400);
                            out.push({ title: text, url: href, card });
                        }
                        return out;
                    }"""
                )

                seen_urls: set[str] = set()
                extracted = 0
                must_contain = src.get("url_must_contain", "")
                for item in raw_links:
                    href = item["url"]
                    if href in seen_urls or href.rstrip("/") == url.rstrip("/"):
                        continue
                    if must_contain and must_contain.lower() not in href.lower():
                        continue
                    seen_urls.add(href)
                    card_text = item.get("card", item["title"])
                    loc = extract_city_from_card(card_text, src.get("location_hint", ""))
                    all_leads.append(
                        {
                            "source": src["name"],
                            "category": src.get("category", ""),
                            "title": item["title"],
                            "location": loc,
                            "url": href,
                            "snippet": page_title[:80],
                            "card_text": card_text,
                            "contract": infer_contract_from_text(card_text),
                        }
                    )
                    extracted += 1

                msg = f"[OK] {src['name']} : {extracted} liens analysés"
                print(msg)
                status_log.append(msg)
            except Exception as exc:
                msg = f"[WARN] {src['name']} : erreur ({str(exc).splitlines()[0][:100]})"
                print(msg)
                status_log.append(msg)
            finally:
                page.close()

        browser.close()
    return all_leads, status_log


def enrich_contracts_from_detail_pages(leads: list[dict[str, Any]], max_pages: int = 20) -> None:
    """Visit detail pages for shortlisted leads with unknown contract type to catch hidden internships."""
    to_check = [ld for ld in leads if ld.get("contract", "inconnu") == "inconnu"][:max_pages]
    if not to_check:
        return

    print(f"[INFO] Vérification du type de contrat sur {len(to_check)} fiche(s) détaillée(s)...")
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(channel="chrome", headless=True)
        except Exception:
            browser = p.chromium.launch(headless=True)
        context = browser.new_context(user_agent=USER_AGENT, locale="fr-FR")

        for ld in to_check:
            page = context.new_page()
            try:
                page.goto(ld["url"], wait_until="domcontentloaded", timeout=18000)
                page.wait_for_timeout(1500)
                full_text = page.evaluate(
                    """() => {
                        const main = document.querySelector('main, article, [role="main"]') || document.body;
                        return main ? main.innerText : '';
                    }"""
                )
                detected = infer_contract_from_text(full_text)
                if detected != "inconnu":
                    ld["contract"] = detected
                    print(f"       -> {ld['title'][:55]}... => {CONTRACT_DISPLAY.get(detected, detected)}")
            except Exception:
                pass
            finally:
                page.close()

        browser.close()


def matches_country(lead: dict[str, Any], country_mode: str, patterns: dict[str, list[str]]) -> bool:
    if country_mode == "all":
        return True
    loc_text = f" {lead.get('location', '').lower()} "
    url_text = lead.get("url", "").lower()

    if country_mode in ("france", "france_lux", "francophone", "eu"):
        if FOREIGN_URL_OR_LOC_RE.search(loc_text) or FOREIGN_URL_OR_LOC_RE.search(url_text):
            return False

    if country_mode == "france":
        allowed = patterns.get("france", ["france", "paris"])
        iso_codes = ("fr",)
    elif country_mode == "france_lux":
        allowed = patterns.get("france", []) + patterns.get("luxembourg", [])
        iso_codes = ("fr", "lu")
    elif country_mode == "francophone":
        allowed = (
            patterns.get("france", [])
            + patterns.get("luxembourg", [])
            + patterns.get("belgique", [])
            + patterns.get("suisse", [])
        )
        iso_codes = ("fr", "lu", "be", "ch")
    elif country_mode == "eu":
        allowed = (
            patterns.get("france", [])
            + patterns.get("luxembourg", [])
            + patterns.get("belgique", [])
            + patterns.get("suisse", [])
            + patterns.get("eu", [])
        )
        iso_codes = ("fr", "lu", "be", "ch", "de", "nl", "gb", "uk", "es", "it")
    else:
        allowed = [country_mode.lower()]
        iso_codes = ()

    for code in iso_codes:
        if re.search(rf"(?:^|[,\s(]){code}(?:$|[,\s)])", loc_text):
            return True
    return any(contains_term(loc_text, tok) for tok in allowed if not tok.startswith((",", "(")))


def contract_allowed(contract: str, allowed_contracts: set[str], excluded_contracts: set[str], strict_contract: bool) -> bool:
    if "all" in allowed_contracts:
        return True
    if contract in excluded_contracts:
        return False
    if contract == "inconnu":
        return not strict_contract
    return contract in allowed_contracts


def score_and_filter_lead(
    lead: dict[str, Any],
    include_kw: list[str],
    exclude_kw: list[str],
    strong_signals: list[str],
    priority_locs: list[str],
    country_mode: str,
    country_patterns: dict[str, list[str]],
    location_terms: list[str],
    lang_filter: str,
    excluded_contracts: set[str],
) -> tuple[bool, int, list[str], str]:
    blob = f"{lead.get('title', '')} {lead.get('snippet', '')} {lead.get('location', '')}"
    title_text = lead.get("title", "")

    if not matches_country(lead, country_mode, country_patterns):
        return False, 0, [], ""
    if location_terms:
        loc_blob = f"{lead.get('location', '')} {title_text}".lower()
        if not any(term in loc_blob for term in location_terms):
            return False, 0, [], ""

    lead_lang = detect_lead_lang(title_text, lead.get("snippet", ""))
    if lang_filter != "all" and lead_lang != lang_filter:
        return False, 0, [], lead_lang

    # Quick rejection if card already revealed an excluded contract (stage, alternance, etc.)
    if lead.get("contract") in excluded_contracts:
        return False, 0, [], lead_lang

    for bad in exclude_kw:
        if contains_term(title_text, bad):
            return False, 0, [], lead_lang

    match_surface = f"{title_text} {lead.get('snippet', '')}"
    matched = [kw for kw in include_kw if contains_term(match_surface, kw)]
    if not matched:
        return False, 0, [], lead_lang

    points = len(matched) * 2
    for sig in strong_signals:
        if contains_term(match_surface, sig):
            points += 3
    if any(contains_term(blob, loc) for loc in priority_locs):
        points += 2

    return True, points, matched[:6], lead_lang


def lead_id(lead: dict[str, Any]) -> str:
    key = f"{lead.get('url', '')}|{lead.get('title', '')}".encode("utf-8")
    return hashlib.sha1(key).hexdigest()[:12]


def main() -> None:
    profile_cfg = yaml.safe_load(PROFILE_PATH.read_text(encoding="utf-8"))
    filters = profile_cfg.get("scanner_filters", {})
    defaults = filters.get("defaults", {})
    default_contracts = ",".join(defaults.get("contracts", ["cdi", "cdd"]))

    parser = argparse.ArgumentParser(description="Scanner de veille d'offres R&D FR/Francophone/EU.")
    parser.add_argument("--only-api", action="store_true", help="Scanne uniquement les APIs JSON publiques et RSS")
    parser.add_argument("--source", default=None, help="Filtre les sources dont le nom contient cette chaîne")
    parser.add_argument(
        "--country",
        default=defaults.get("country", "france"),
        help="Filtre pays/zone : france (défaut), francophone (FR/BE/LU/CH), france_lux, eu, all",
    )
    parser.add_argument(
        "--location",
        default=None,
        help="Filtre libre de villes séparées par virgules (ex: 'paris,saclay,metz')",
    )
    parser.add_argument(
        "--lang",
        choices=["fr", "en", "all"],
        default=defaults.get("lang", "all"),
        help="Filtre langue de l'offre : fr, en, ou all (défaut)",
    )
    parser.add_argument(
        "--contract",
        default=default_contracts,
        help="Types de contrats autorisés séparés par virgules (ex: cdi,cdd | cdi | all). Défaut : cdi,cdd",
    )
    parser.add_argument(
        "--strict-contract",
        action="store_true",
        help="Exclut aussi les offres dont le type de contrat n'a pas pu être confirmé ('Inconnu')",
    )
    parser.add_argument(
        "--no-verify-contract",
        action="store_true",
        help="Désactive la vérification du contrat sur la fiche détaillée (plus rapide)",
    )
    parser.add_argument("--reset-seen", action="store_true", help="Ignore l'historique inbox/seen.json")
    args = parser.parse_args()

    portals_cfg = yaml.safe_load(PORTALS_PATH.read_text(encoding="utf-8"))

    include_kw = filters.get("include_keywords", [])
    exclude_kw = filters.get("exclude_keywords", [])
    country_patterns = filters.get("country_patterns", {})
    location_terms = [t.strip().lower() for t in (args.location or "").split(",") if t.strip()]

    allowed_contracts = {c.strip().lower() for c in args.contract.split(",") if c.strip()}
    if "all" in allowed_contracts:
        excluded_contracts: set[str] = set()
    else:
        excluded_contracts = set(defaults.get("exclude_contracts", ["stage", "alternance", "these", "postdoc"]))
        excluded_contracts -= allowed_contracts

    strong_signals = (
        profile_cfg.get("scoring_rubric", {})
        .get("blocks", {})
        .get("A_technical_match", {})
        .get("strong_signals", [])
    )
    locs = profile_cfg.get("targeting", {}).get("target_locations", {})
    priority_locs = locs.get("priority_1", []) + locs.get("priority_2", [])

    sources = [s for s in portals_cfg.get("sources", []) if s.get("enabled", True)]
    if args.source:
        sources = [s for s in sources if args.source.lower() in s["name"].lower()]
    if args.only_api:
        sources = [s for s in sources if s.get("type") != "playwright"]

    api_adapters = {
        "greenhouse": scan_greenhouse,
        "lever": scan_lever,
        "ashby": scan_ashby,
        "smartrecruiters": scan_smartrecruiters,
        "rss": scan_rss,
    }

    raw_leads: list[dict[str, Any]] = []
    status_log: list[str] = []

    pw_sources = []
    for src in sources:
        stype = src.get("type", "")
        if stype == "playwright":
            pw_sources.append(src)
            continue
        adapter = api_adapters.get(stype)
        if not adapter:
            continue
        try:
            items = adapter(src)
            raw_leads.extend(items)
            msg = f"[OK] {src['name']} ({stype}) : {len(items)} offres récupérées"
            print(msg)
            status_log.append(msg)
        except Exception as exc:
            msg = f"[WARN] {src['name']} ({stype}) : {str(exc).splitlines()[0][:100]}"
            print(msg)
            status_log.append(msg)

    if pw_sources:
        pw_leads, pw_logs = scan_playwright_sources(pw_sources)
        raw_leads.extend(pw_leads)
        status_log.extend(pw_logs)

    # First-pass filter (country, lang, keywords, card-level contract)
    shortlisted: list[dict[str, Any]] = []
    dedup_urls: set[str] = set()
    for lead in raw_leads:
        if not lead.get("url") or lead["url"] in dedup_urls:
            continue
        dedup_urls.add(lead["url"])
        ok, pts, matched, lead_lang = score_and_filter_lead(
            lead,
            include_kw,
            exclude_kw,
            strong_signals,
            priority_locs,
            args.country.lower(),
            country_patterns,
            location_terms,
            args.lang,
            excluded_contracts,
        )
        if not ok:
            continue
        lead["lang"] = lead_lang
        lead["relevance_points"] = pts
        lead["matched_keywords"] = matched
        shortlisted.append(lead)

    # Second-pass contract verification on detail pages (catches hidden Stage / Alternance / Thèse)
    if not args.no_verify_contract and shortlisted:
        enrich_contracts_from_detail_pages(shortlisted)

    INBOX_DIR.mkdir(parents=True, exist_ok=True)
    seen: set[str] = set()
    if SEEN_PATH.exists() and not args.reset_seen:
        try:
            seen = set(json.loads(SEEN_PATH.read_text(encoding="utf-8")))
        except Exception:
            seen = set()

    filtered: list[dict[str, Any]] = []
    dropped_contracts: list[str] = []
    for lead in shortlisted:
        c = lead.get("contract", "inconnu")
        if not contract_allowed(c, allowed_contracts, excluded_contracts, args.strict_contract):
            dropped_contracts.append(f"{lead['source']} — {lead['title']} ({CONTRACT_DISPLAY.get(c, c)})")
            continue
        lid = lead_id(lead)
        lead["id"] = lid
        lead["is_new"] = lid not in seen
        filtered.append(lead)
        seen.add(lid)

    filtered.sort(key=lambda x: (x["is_new"], x["relevance_points"]), reverse=True)

    SEEN_PATH.write_text(json.dumps(sorted(seen), indent=2), encoding="utf-8")
    (INBOX_DIR / "leads.json").write_text(
        json.dumps(
            {
                "scanned_at": datetime.now().isoformat(timespec="seconds"),
                "filters": {
                    "country": args.country,
                    "location": args.location,
                    "lang": args.lang,
                    "contract": args.contract,
                    "strict_contract": args.strict_contract,
                },
                "sources_checked": len(sources),
                "total_raw": len(raw_leads),
                "total_matched": len(filtered),
                "dropped_by_contract": dropped_contracts,
                "status_log": status_log,
                "leads": filtered,
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    new_count = sum(1 for x in filtered if x["is_new"])
    filter_summary = f"zone=`{args.country}` • langue=`{args.lang}` • contrat=`{args.contract}`"
    if args.location:
        filter_summary += f" • lieu=`{args.location}`"

    md_lines = [
        "# Inbox Veille R&D — Career-OPS",
        "",
        f"*Scan du {datetime.now().strftime('%Y-%m-%d %H:%M')} ({filter_summary}) — "
        f"{len(sources)} source(s) interrogée(s), **{len(filtered)}** offre(s) retenue(s) "
        f"({new_count} nouvelle(s), {len(dropped_contracts)} écartée(s) par filtre contrat).*",
        "",
        "## Offres retenues (triées par pertinence)",
        "",
        "| New | Contrat | Lang | Pts | Source | Poste | Lieu | Mots-clés |",
        "| :-: | :---: | :-: | :-: | :--- | :--- | :--- | :--- |",
    ]
    if not filtered:
        md_lines.append("| — | — | — | — | — | *Aucune offre correspondant aux filtres actifs* | — | — |")
    else:
        for item in filtered[:60]:
            badge = "NEW" if item["is_new"] else "vu"
            contract_lbl = CONTRACT_DISPLAY.get(item.get("contract", "inconnu"), "Inconnu")
            title_safe = item["title"].replace("|", "/")
            loc_safe = item["location"].replace("|", "/")
            kw_str = ", ".join(item["matched_keywords"])
            md_lines.append(
                f"| `{badge}` | `{contract_lbl}` | `{item['lang'].upper()}` | **{item['relevance_points']}** | "
                f"{item['source']} | [{title_safe}]({item['url']}) | {loc_safe} | {kw_str} |"
            )

    if dropped_contracts:
        md_lines.extend(["", "## Offres écartées par le filtre contrat", ""])
        for d in dropped_contracts:
            md_lines.append(f"- {d}")

    md_lines.extend(["", "## Journal des sources", ""])
    for log_line in status_log:
        md_lines.append(f"- {log_line}")

    leads_md = INBOX_DIR / "leads.md"
    leads_md.write_text("\n".join(md_lines) + "\n", encoding="utf-8")
    print(
        f"\n[OK] Digest généré : {leads_md} ({len(filtered)} offres retenues, "
        f"{len(dropped_contracts)} écartées par contrat | {filter_summary})"
    )


if __name__ == "__main__":
    main()
