# CvGen — Générateur de CV A4 (YAML → PDF) & Pipeline Career-OPS

Outil local en Python + Playwright pour :
1. **Générer un CV PDF 1 page A4 stricte** (bilingue **FR / EN**, texte 100 % sélectionnable, liens cliquables, zéro débordement) à partir d'un simple fichier YAML.
2. **Piloter sa recherche d'emploi à la Career-OPS** : veille d'offres filtrée (pays, langue, type de contrat), évaluation multi-critères sur 5, adaptation ciblée du CV avec garde-fou anti-hallucination, et suivi des candidatures.

> **Confidentialité par conception** : tous vos fichiers personnels (`cv.yaml`, photo, PDF, `master/*.yaml`, `applications/`, `inbox/`, `tracker.*`) sont automatiquement exclus par `.gitignore`. Seul le moteur générique et les templates d'exemple (`*.example.yaml`) sont versionnés sur GitHub.

---

## Prérequis

- **Python 3.10+**
- **Google Chrome** installé (ou Chromium installé via `playwright install chromium`)

---

## Installation rapide (5 minutes)

### 1. Cloner le dépôt et installer les dépendances

**Windows (PowerShell) :**
```powershell
git clone <URL_DU_REPO> CvGen
cd CvGen
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

**macOS / Linux :**
```bash
git clone <URL_DU_REPO> CvGen
cd CvGen
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

*(Si vous n'avez pas Google Chrome installé sur votre machine, installez Chromium pour Playwright :)*
```bash
# Windows : .\.venv\Scripts\playwright.exe install chromium
# macOS/Linux : .venv/bin/playwright install chromium
```

### 2. Générer vos fichiers personnels

Lancez l'assistant interactif pour créer automatiquement `cv.yaml`, `master/cv_master.yaml`, `master/profile.yaml` et `master/portals.yaml` :

```powershell
# Windows
.\.venv\Scripts\python.exe scripts/init_profile.py

# macOS / Linux
.venv/bin/python scripts/init_profile.py
```

*(Alternative sans questions : ajoutez `--from-examples` pour copier directement les templates `*.example.yaml`, puis éditez-les à la main.)*

### 3. Personnaliser votre CV et compiler votre premier PDF

1. Éditez `cv.yaml` avec vos expériences, compétences, projets et formation (utilisez `**texte**` pour mettre en gras).
2. *(Optionnel)* Déposez votre photo portrait à la racine (ex. `photo.jpeg`) — elle est centrée et optimisée automatiquement dans le PDF. Si vous ne voulez pas de photo, retirez simplement la ligne `photo:` dans `cv.yaml`.
3. Compilez le PDF A4 et générez un aperçu PNG :

```powershell
# Windows
.\.venv\Scripts\python.exe build.py --strict --preview

# macOS / Linux
.venv/bin/python build.py --strict --preview
```

Le script génère `CV_<Votre_Nom>.pdf` et `preview.png`, puis vérifie :
- le taux de remplissage vertical de la page A4,
- `overflow: 0 px` (vertical et barre de contact),
- le nombre de pages (`1` strictement en mode `--strict`),
- les liens cliquables (`tel:`, `mailto:`, LinkedIn).

---

## Utiliser la pipeline Career-OPS

### 1. Veille d'offres automatisée (`scan_jobs.py`)

Configurez vos critères/mots-clés dans `master/profile.yaml` et vos entreprises/portails cibles dans `master/portals.yaml` (APIs JSON publiques Greenhouse / Lever / Ashby / SmartRecruiters, flux RSS, ou portails dynamiques via Playwright).

```powershell
# Veille par défaut (selon master/profile.yaml)
.\.venv\Scripts\python.exe scripts/scan_jobs.py

# Pays francophones (France, Belgique, Luxembourg, Suisse), CDI/CDD uniquement
.\.venv\Scripts\python.exe scripts/scan_jobs.py --country francophone --contract cdi,cdd

# CDI confirmé uniquement, offres en français uniquement
.\.venv\Scripts\python.exe scripts/scan_jobs.py --country france --lang fr --contract cdi --strict-contract

# Cibler des villes précises
.\.venv\Scripts\python.exe scripts/scan_jobs.py --location "paris,lyon,grenoble"

# Passe rapide uniquement sur les APIs JSON publiques
.\.venv\Scripts\python.exe scripts/scan_jobs.py --only-api
```

Les offres retenues sont enregistrées dans `inbox/leads.md` (avec détection automatique des stages/alternances/thèses cachés sur les fiches détaillées).

### 2. Créer un dossier de candidature et compiler un CV dédié

```powershell
# 1. Créer le dossier (extrait la fiche de poste depuis l'URL et détecte FR/EN)
.\.venv\Scripts\python.exe scripts/new_app.py --company "Acme" --role "Ingenieur Logiciel" --url "https://..."

# 2. Adapter applications/<dossier>/cv.yaml puis vérifier qu'aucun fait n'a été inventé
.\.venv\Scripts\python.exe scripts/verify_facts.py applications/<dossier>/cv.yaml --strict

# 3. Compiler le PDF dédié (1 page A4 stricte + aperçu PNG)
.\.venv\Scripts\python.exe build.py --app applications/<dossier> --strict --preview

# 4. Mettre à jour le suivi (tracker.md & tracker.csv)
.\.venv\Scripts\python.exe scripts/tracker.py update applications/<dossier> --status applied --score 4.5 --note "Candidature envoyée"
```

### 3. Piloter l'outil avec un agent IA (Antigravity / Claude Code / Codex)

Le projet inclut le playbook `.agents/skills/career-ops/SKILL.md`. Si vous ouvrez ce dossier dans un IDE/agent compatible, vous pouvez piloter tout le workflow en langage naturel :
- *« Lance une veille en France en CDI/CDD »*
- *« Évalue cette offre : [URL ou fiche collée] »*
- *« Adapte mon CV pour cette offre, vérifie les faits et compile le PDF 1 page »*
- *« Rédige une lettre de motivation et un message LinkedIn pour cette candidature »*
- *« Prépare l'entretien technique et des réponses STAR »*

---

## Architecture du dépôt

```text
CvGen/
├── .agents/skills/career-ops/SKILL.md  # Playbook IA générique (modes scan, eval, tailor, letter, prep)
├── master/
│   ├── cv_master.example.yaml          # Template source de vérité (variantes FR/EN, guardrails)
│   ├── profile.example.yaml            # Template critères de ciblage, scoring et filtres veille
│   └── portals.example.yaml            # Template sources de veille (ATS JSON, RSS, Playwright)
├── scripts/
│   ├── init_profile.py                 # Assistant de création des fichiers personnels
│   ├── scan_jobs.py                    # Veille multi-sources avec filtres pays / langue / contrat
│   ├── new_app.py                      # Initialisation d'une candidature + extraction URL
│   ├── verify_facts.py                 # Garde-fou anti-hallucination & confidentialité
│   └── tracker.py                      # Tableau de bord tracker.md & tracker.csv
├── build.py                            # Compilateur HTML/CSS -> PDF A4 1 page (FR/EN, --strict)
├── style.css                           # Feuille de style A4 personnalisable
├── cv.example.yaml                     # Exemple de CV prêt à compiler
├── requirements.txt                    # Dépendances Python
└── .gitignore                          # Exclut toutes vos données personnelles
```
