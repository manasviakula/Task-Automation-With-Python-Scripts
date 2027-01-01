# NEXUS — Accessible Intelligent File Automation Assistant

> **"Automation Without Barriers."**

NEXUS is an accessible, local Python-powered file organization and automation web application built for the **CodeAlpha Python Programming Internship**. Designed around the belief that automation should work for everyone — including people who are deaf, hard of hearing, non-speaking, or prefer traditional button controls — NEXUS unifies **Voice Commands**, **Text Commands**, and **Manual Button Controls** over a single safe Python backend.

---

## Accessibility First

Every core workflow can be completed without speaking and without listening to audio:

- **Three Equal Interaction Modes** on the homepage:
  - **A. Talk to NEXUS** — Web Speech API voice interaction (`SpeechRecognition` / `webkitSpeechRecognition` + `SpeechSynthesis`).
  - **B. Type to NEXUS** — Full text-based command input & clickable suggested command chips (zero microphone required).
  - **C. Explore Manually** — Large, keyboard-accessible step-by-step button workflow.
- **Visual Captions for Everything** — Every recognized word and spoken reply appears live in text inside the **Live Caption** bar and **Conversation Log** (`role="log"`, `aria-live="polite"`). Optional spoken audio can be toggled on or off anytime.
- **7 Distinct Visual Statuses** (icon + shape + label, never color alone): `READY`, `LISTENING`, `PROCESSING`, `AWAITING CONFIRMATION`, `ORGANIZING`, `COMPLETED`, and `ERROR`.
- **Keyboard & Screen-Reader Support** — Skip link, semantic landmarks, explicit `<label>` elements, `aria-live` / `aria-pressed` / `aria-expanded` / `aria-current`, visible champagne gold `:focus-visible` outlines, high-contrast ivory-on-black typography, and responsive `@container` tables.

---

## Official Colour Palette

Black + Champagne Gold only:

- Main Background: `#090909`
- Secondary Background: `#121212`
- Card Background: `#1A1A1A`
- Champagne Gold: `#D6B77A`
- Light Gold: `#E8D5A8`
- Muted Gold: `#A88B56`
- Primary Text: `#F5F1E8`
- Secondary Text: `#A8A29A`

---

## Features & Supported Commands

Both **Voice** and **Text** connect to the same Python `/api/command` endpoint:

- `"Hello Nexus"`
- `"Select a folder"`
- `"Organize my downloads"` *(safely prompts you to choose your Downloads folder — never auto-scans)*
- `"Scan my files"`
- `"Show my documents"`
- `"Organize my files"` *(always previews & waits for explicit confirmation before moving files)*
- `"Yes"` / `"Confirm"` *(only executes when a preview is actively awaiting confirmation)*
- `"No"` / `"Cancel"`
- `"Show my recent activity"`
- `"How many files were organized?"`
- `"Generate a report"`
- `"Help me"`

### Smart File Categorization

- **Images**: `.jpg`, `.jpeg`, `.png`, `.gif`, `.svg`, `.webp`
- **Documents**: `.pdf`, `.doc`, `.docx`, `.txt`, `.ppt`, `.pptx`
- **Spreadsheets**: `.csv`, `.xlsx`, `.xls`
- **Videos**: `.mp4`, `.mkv`, `.avi`, `.mov`
- **Audio**: `.mp3`, `.wav`, `.aac`
- **Code**: `.py`, `.java`, `.js`, `.html`, `.css`, `.cpp`
- **Archives**: `.zip`, `.rar`, `.7z`
- **Others**: Remaining unsupported or extensionless files

### Safety & Architecture

- **Local-First Architecture**: Standard browsers cannot pass unrestricted disk paths to remote servers. NEXUS runs locally via Python Flask and only accepts folders explicitly chosen through the native desktop folder picker (or verified local path fallback).
- **Zero Data Loss**: Preview-first confirmation, duplicate auto-renaming (`photo.jpg` → `photo_1.jpg` → `photo_2.jpg`), untouched subfolders, zero deletion, and protected app/system/drive-root paths.
- **SQLite History & CSV Summary Reports**: Stores filename, category, original location, destination location, timestamp, operation status, and execution time (`ms`). Downloadable UTF-8 CSV reports include full operation rows plus a summary block (`Total Files Scanned`, `Successfully Organized Files`, `Skipped Files`, `Failed Operations`, `Execution Time`, and `File Categories`).

---

## Project Structure

```text
NEXUS/
├── app.py                  # Flask backend, /api/command router & authorized endpoints
├── organizer.py            # Python file scanning, safety validation, timing & safe move engine
├── database.py             # SQLite persistence layer with safe migrations
├── reports.py              # CSV automation report generator with summary block
├── requirements.txt        # Minimal Python dependencies
├── README.md               # Documentation
│
├── templates/
│   ├── index.html          # Talk / Type / Explore modes, Assistant Panel & Manual Workspace
│   ├── preview.html        # Category summary, mapping table, confirmation & completion screen
│   └── activity.html       # Searchable SQLite activity log & CSV download
│
├── static/
│   ├── css/style.css       # Black + Champagne Gold accessible design system
│   ├── js/script.js        # Unified voice, text, caption, status & manual controller
│   └── images/             # NEXUS SVG brand emblem
│
├── database/nexus.db       # Auto-created SQLite database
└── logs/                   # Application & automation logs
```

---

## Installation & How to Run

```powershell
cd NEXUS
python -m pip install -r requirements.txt
python app.py
```

*(On Windows where `python` opens the Microsoft Store alias, use `py` instead: `py -m pip install -r requirements.txt` and `py app.py`.)*

Then open **`http://127.0.0.1:5000`** in Chrome or Edge (recommended for live microphone speech recognition; text commands and buttons work in all modern browsers).

---

*Built with Python, Flask, SQLite, HTML5, CSS3, JavaScript, and the Web Speech API for the CodeAlpha Python Programming Internship.*
