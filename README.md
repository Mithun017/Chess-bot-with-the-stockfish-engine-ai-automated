<p align="center">
  <img src="web/logo.png" alt="CheckPoint 64 Logo" width="110" />
</p>

<h1 align="center">CheckPoint 64</h1>

<p align="center">
  <strong>Real-Time Chess Analysis & Coaching Assistant · Stockfish 19 + 2D Chess OCR + NVIDIA AI Coach</strong>
</p>

**CheckPoint 64** is a Windows desktop chess assistant built with Python, **Stockfish 19**, **2D Chess OCR** (`AndrewSpano/2d-chess-ocr` YOLO26 ONNX), and **NVIDIA NIM**. It docks cleanly alongside Google Chrome or Microsoft Edge as a compact, single-viewport side panel, tracks live **Chess.com** games in real time (`40ms` frame checks / `250ms` full DOM + OCR sync), auto-detects whether you play White or Black, and delivers calibrated move recommendations, live 10-category move grading, opening theory guidance, Win/Draw/Loss odds, and crisp plain-English AI coaching.

It is strictly **read-only**—it observes public browser accessibility state and screen pixels inside the chessboard bounds and never clicks, injects scripts into Chess.com, or plays moves on your behalf.

---

## Table of Contents

1. [What Was Built & Key Features](#what-was-built--key-features)
2. [How It Was Built (Architecture Stack)](#how-it-was-built-architecture-stack)
3. [System Agents & Background Workers](#system-agents--background-workers)
4. [End-to-End Workflow Diagram](#end-to-end-workflow-diagram)
5. [How the Recommendation & Grading System Works](#how-the-recommendation--grading-system-works)
6. [How the 2D Chess OCR Vision Pipeline Works](#how-the-2d-chess-ocr-vision-pipeline-works)
7. [Quick Start & Launch Modes](#quick-start--launch-modes)
8. [NVIDIA AI Configuration](#nvidia-ai-configuration)
9. [Project Structure](#project-structure)
10. [Testing & Verification](#testing--verification)

---

## What Was Built & Key Features

* **Live Side-by-Side Chess.com Bridge**: Automatically detects and snaps Chrome or Edge Chess.com windows (`Play Bots`, `Play Online`, `Play`, and `Classroom`) on the left while docking the **CheckPoint 64** panel on the right in a clean native Windows title-bar window with custom logo icons (`web/logo.png`, `icon.ico`, Desktop shortcut).
* **Single-Viewport Zero-Scroll UI (`web/index.html`)**: Styled around the CheckPoint 64 palette (Deep Midnight Navy, Steel-Sapphire Blue, and Champagne Gold) with high-contrast cream (`#efe3c4`) and sapphire (`#4d7cb3`) squares, obsidian Black (`#141820` with gold details) and ivory White (`#fcf8ec`) pieces, an amber-gold best-move arrow, glowing red/green `LIVE` status dot, and offline **Simulator** mode with interactive click-to-move and custom FEN loading.
* **Three-Tier Live Sync + Auto-Healing**: Combines fast Windows UI Automation DOM reading, animation-settled pixel tracking (`FrameTracker`), and ONNX **2D Chess OCR** with rollback recovery so missed frames, mid-game joins (Move 20+), 2-square pawn pushes, or scrolled move lists recover automatically without manual reloads.
* **Flexible Strategy & ELO Calibration**: Switch instantly between **Best Move**, **Sacrifice**, and **Play Dumb** (deliberately plays weak moves for 2 turns, then reverts automatically to Best Move), or calibrate Stockfish from **200–3200 ELO** up to **Max** full strength.
* **35-Line Opening Repertoire & Detector**: Includes **15 White openings** and **20 Black defenses** in a 2-column selector plus **Auto Flow**, which detects your opponent's opening and offers one-click counter-defense selection.
* **Live 10-Grade Match Counter & Game Outlook**: Grades your moves in real time (`Brilliant !!`, `Great !`, `Best ★`, `Excellent`, `Good`, `Book`, `Inaccuracy ?!`, `Mistake ?`, `Miss ✕`, `Blunder ??`) and displays exact **Win / Draw / Opponent %** outlook alongside material balance, king safety, and phase tips.
* **AI Coach (`core/ai.py`)**: Explains the tactical and positional idea behind Stockfish's recommended move in 1–2 crisp plain-English sentences, falling back smoothly to deterministic local analysis (`core/coach.py`) when offline or without an API key.

---

## How It Was Built (Architecture Stack)

| Layer | Technology | Role in CheckPoint 64 |
| --- | --- | --- |
| **Backend Coordinator** | Python 3.12 (`ThreadingHTTPServer` + RLock) | Thread-safe state management (`services/web_server.py`), sequence-based polling (`/api/state`), and job cancellation |
| **Browser & DOM Access** | Windows UI Automation (`uiautomation` + `pywin32`) | Filtered tree queries (`core/access.py`) reading Chess.com URL, controls, and move lists without injecting into the browser |
| **Fast Visual Tracking** | `mss` + OpenCV + NumPy | Low-latency frame capture, luminance orientation detection, and animation-settled `FrameTracker` (`core/vision.py`) |
| **2D Board OCR** | `onnxruntime` + `AndrewSpano/2d-chess-ocr` | YOLO26 ONNX inference (`yolo26m-finetuned.onnx` / `yolo26n-finetuned.onnx`) converting board screenshots directly into FEN, orientation, and turn (`core/ocr.py`) |
| **Chess Logic & Search** | `python-chess` + Stockfish 19 UCI | Legal move validation, PGN/SAN replay (`core/external.py`), UCI `MultiPV` / `UCI_ShowWDL` / `UCI_Elo` search (`core/engine.py`) |
| **Natural Language AI** | NVIDIA NIM Chat Completions API | Asynchronous LLM coaching via `nvidia/nemotron-3.5-lightning-30b-a3b` (`core/ai.py`) |
| **Frontend Panel** | Vanilla HTML5 / CSS3 / SVG / JS (`web/index.html`) | Zero-flicker `50ms` state polling hosted in an isolated Edge/Chrome `--app` window (`core/launcher.py`) |
| **Fallback / Desktop GUI** | PyQt6 + SQLite | Optional `--qt` desktop mode (`ui/windows.py`, `services/history.py`) and smoke verification |

---

## System Agents & Background Workers

The backend (`ChessBridgeService` in `services/web_server.py`) orchestrates **five specialized cooperating agents/worker threads**:

1. **Live Sync & Recovery Agent (`_monitor_loop` + `core/external.py` + `core/access.py`)**
   * Runs every `40ms` (`0.04s`) for visual checks and performs full UIA + OCR synchronization every `250ms` (`0.25s`).
   * Validates the active Chess.com URL/page type (`bot`, `online`, `classroom`), disambiguates Chess.com figurine notation via Laplacian edge energy (`replay`), and cross-checks `prev.move_stack` via `_history_matches_tokens` so corrupted move tails are never trusted.
   * Hooks `sync_finished_moves` when a game ends so final checkmate moves are still graded before the end-game modal covers controls.

2. **Pixel Motion & Orientation Agent (`FrameTracker` & `detect_orientation` in `core/vision.py`)**
   * Normalizes each 8×8 square patch (`mean`-centered, `std`-scaled) so yellow/blue last-move square highlights do not distort piece matching.
   * Tracks touched squares (`_move_squares`) across 1-ply, 2-ply, castling, and en-passant transitions.
   * Enforces an **animation-settle gate** (`settle_delta <= 0.14` across consecutive frames) so a sliding 2-square pawn push (`e7 → e5`) never falsely commits while passing over the intermediate square (`e6`).
   * Automatically verifies White vs Black board orientation using piece brightness gradients (`_orientation_by_luminance`) and strict template matching (`Recognizer`).

3. **2D Chess OCR Vision Agent (`core/ocr.py`)**
   * Runs local YOLO26 ONNX inference on a padded chessboard crop (`_grab_ocr_crop`) whenever connecting cold, joining mid-game, recovering from DOM/UIA lag, or detecting orientation flips.
   * Can seed any mid-game position directly (`board_from_ocr`), advance 1–2 plies cleanly (`step_by_ocr`), or self-heal a diverged move stack by rolling back 1–2 plies on a confirmed dual read.

4. **Stockfish 19 Strategy & Grading Agent (`_engine_loop` + `_drain_grade_queue` in `services/web_server.py` & `core/engine.py`)**
   * Uses a single persistent Stockfish 19 UCI engine protected by `threading.Condition` and cancellation flags so rapid moves immediately preempt stale searches.
   * Runs a fast preview search (`0.16s` / depth `14`) on your turn for instant arrow feedback, then refines with your selected speed/strategy/ELO/opening profile, and drains `_grade_queue` in idle windows to classify every played move.

5. **AI Coach Agent (`_ai_loop` in `core/ai.py`)**
   * Runs asynchronously behind Stockfish so network latency never delays move arrows or evaluation bars.
   * Summarizes Stockfish's best move, score, and top PV line into a concise coaching note via NVIDIA NIM (`max_tokens: 72`, `enable_thinking: False`, capped at 190 chars) with deterministic local fallback (`core/coach.insight`).

---

## End-to-End Workflow Diagram

```mermaid
flowchart TD
    A["Chess.com Browser Window (Chrome / Edge)"] --> B{"Live Monitor Loop (40ms fast / 250ms full sync)"}

    B -->|"Filtered UIA + Bounds"| C["core/access.py & core/external.py\n(URL check, Notation & Figurine Replay)"]
    B -->|"Board Screenshot (mss)"| D["core/vision.py (FrameTracker)\n(Normalized Patch Diff + Animation Settle Check)"]
    B -->|"Padded Board Crop"| E["core/ocr.py (2D Chess OCR ONNX)\n(16-Class YOLO26 -> FEN, Flipped, Last-Move Turn)"]

    C -->|"DOM Move List Priority"| F["Synchronized chess.Board State + History"]
    D -->|"Settled 1-2 Ply Pixel Step"| F
    E -->|"Mid-Game Seed / Lag Fallback / Rollback Auto-Heal"| F

    F --> G["ChessBridgeService (services/web_server.py)"]

    G -->|"Game State + Sequence Bump"| H["Opening Detector (core/openings.py)\n& Game Outlook (Win/Draw/Loss %)"]
    G -->|"Search Job (Fast -> Strategy / ELO)"| I["Stockfish 19 Agent (core/engine.py)\nBest Move | Sacrifice | Play Dumb | ELO 200-3200 / Max"]
    G -->|"Played Move Queue"| J["Move Grader (core/coach.py)\n10 Categories (!!, !, ★, Good, Book, ?!, ?, ✕, ??)"]

    I --> K["Best Move, Arrow, Score & PV"]
    K -->|"Async Prompt (FEN + Best Line)"| L["AI Coach Agent (core/ai.py)\nNVIDIA NIM / Local Tactical Fallback"]

    H --> M["Browser Panel UI (web/index.html @ 127.0.0.1:18765)\nZero-Scroll Fixed Dock"]
    K --> M
    J --> M
    L --> M
```

---

## How the Recommendation & Grading System Works

### 1. Multi-Mode Move Selection (`core/engine.py`, `services/web_server.py`)
* **Two-Stage Responsiveness**: On your turn, Stockfish runs a `Fast` single-PV pass first (`~0.16s`) so the board arrow and SAN appear almost immediately, then triggers refinement if deeper settings (`Balanced` `2.0s` or `Deep` `7.0s`), **Sacrifice**, **Play Dumb**, **ELO**, or **Opening** rules apply.
* **Best Move**: Uses full Stockfish search (`UCI_LimitStrength: False` when ELO is `Max`).
* **Sacrifice (`pick_strategy_line`)**: Searches up to 8 candidate lines (`MultiPV`), checks genuine tactical sacrifices (`is_sacrifice` inspecting opponent capture/recapture material loss while defending/attacking), and picks a forcing winning sacrifice that preserves a clear advantage.
* **Play Dumb (`dumb_left = 2`)**: Evaluates up to 16 moves, deliberately selects a weak/sub-optimal move (`~250–700 cp` worse without hanging instant mate-in-1 when avoidable) for your next **2 turns**, then automatically switches back to **Best Move**.
* **ELO Calibration (`200–3200` & `Max`)**:
  * **`1320–3190`**: Uses Stockfish's built-in `UCI_LimitStrength = true` and `UCI_Elo`.
  * **`200–1319`**: Uses `_pick_low_elo_line` over multi-PV candidates with scaled centipawn error bands appropriate to beginner ratings.
  * **`Max`**: Disables strength limiting (`UCI_LimitStrength = false`) for maximum accuracy.
* **Opening Repertoire (`core/openings.py`)**: Matches exact main-line book moves across **15 White openings** (Italian, Ruy Lopez, Scotch, Vienna, King's Gambit, London, Queen's Gambit, Catalan, English, Reti, etc.) and **20 Black defenses** (Sicilian, French, Caro-Kann, Pirc, Scandinavian, King's Indian, Nimzo-Indian, Grunfeld, Englund Gambit, etc.). In `Auto` mode, `_DETECTION_INDEX` detects the opponent's opening and suggests one-click counter-lines.

### 2. Win Odds & 10-Grade Move Classification (`core/coach.py`)
* **Win Expectancy & Game Outlook**: Converts centipawn and mate scores into Chess.com-style Win% using the logistic curve `100 / (1 + exp(-0.00368208 * cp))`, and blends it (`65%` CP model + `35%` Stockfish `UCI_ShowWDL`) into **Win / Draw / Loss %** bars.
* **Accurate Same-Depth Move Grading (`_drain_grade_queue`)**: Every player move is compared against the pre-move top 2 engine choices. If a move shows a noticeable Win% drop (`> 8.5`), the grader runs a joint same-depth comparison (`roots=[best_move, played_move]`) to avoid horizon-effect false positives before assigning one of 10 categories:

| Symbol Category | Classification Rule (`core/coach.py`) |
| --- | --- |
| **Brilliant (`!!`)** | Net tactical sacrifice (`is_sacrifice`) in a non-already-crushing game (`Win% < 90`, not forced mate) with `≤ 1.6%` Win% loss, `≥ 52%` Win% after, and `≥ 2.5%` gap over the 2nd line |
| **Great Move (`!`)** | Top/near-top move (`≤ 0.6%` Win% loss) that holds a `≥ 10%` Win% edge over the 2nd-best option (excluding trivial mates) |
| **Best (`★`)** | Top Stockfish move, checkmate, or `≤ 2 cp` drop |
| **Excellent** | `≤ 2.6%` Win% loss (or `≤ 25 cp` drop while maintaining `≥ 80%` Win%) |
| **Good** | `≤ 6.0%` Win% loss |
| **Book** | Early opening/theory move (`≤ 1.5%` Win% loss within balanced `42%–62%` Win%) |
| **Inaccuracy (`?!`)** | `6.0% < Win% loss ≤ 10.5%` |
| **Mistake (`?`)** | `10.5% < Win% loss ≤ 20.0%` |
| **Miss (`✕`)** | Missed forced mate or winning edge (`pre Win% ≥ 80%`, `Win% loss ≥ 14.0%`, `30% ≤ post Win% < 82%`) |
| **Blunder (`??`)** | Allowing opponent forced mate or `> 20.0%` Win% loss |

---

## How the 2D Chess OCR Vision Pipeline Works

Integrated from **[AndrewSpano/2d-chess-ocr](https://github.com/AndrewSpano/2d-chess-ocr)** into `core/ocr.py` and `core/external.py`:

1. **ONNX Model Inference (`_get_session` & `_infer_boxes`)**:
   * Loads `models/yolo26m-finetuned.onnx` (or fallback `models/yolo26n-finetuned.onnx`) via `onnxruntime` on `CPUExecutionProvider`.
   * Captures a padded crop around the Chess.com board (`_grab_ocr_crop` adding `16%` margin to keep board edges and rank coordinates intact), letterboxes to `640×640`, and runs single-pass detection at `conf >= 0.25`.
2. **16-Class Detection Mapping**:
   * Class `0`: `chessboard` bounding box `(bx1, by1, bx2, by2)`
   * Classes `1..6`: `black_pawn`, `black_rook`, `black_bishop`, `black_knight`, `black_king`, `black_queen`
   * Classes `7..12`: `white_pawn`, `white_rook`, `white_bishop`, `white_knight`, `white_king`, `white_queen`
   * Class `13`: `rank_one_id` — if located in the top half (`r1_cy < board_mid_y`), `flipped = True` (playing Black at bottom)
   * Classes `14..15`: `last_move_start_tile` and `last_move_end_tile` — finds the piece overlapping `last_move_end_tile`; if a Black piece just landed there, it infers White's turn (`turn = "w"`), and vice versa
3. **Grid Reconstruction & Sync Modes (`read_board`, `board_from_ocr`, `step_by_ocr`)**:
   * Maps each detected piece center into its `[row][col]` square (accounting for `flipped`) and builds a clean piece-placement FEN (`_build_fen`), inferring legal castling rights (`_infer_castling`).
   * **Cold / Mid-Game Join**: Seeds the board immediately from OCR at any move number (e.g., Move 20 or Move 40) when DOM move history is incomplete or scrolled.
   * **Step Recovery**: Finds unique 1-ply or 2-ply legal transitions (`step_by_ocr`) when `FrameTracker` or UIA missed a move.
   * **Divergence Auto-Heal**: If a transient glitch mis-tracked the last 1–2 plies, dual confirmed OCR (`board_conf >= 0.74`) rolls back 1–2 plies, resolves the exact legal move via `step_by_ocr`, or re-seeds directly so play continues uninterrupted.

---

## Quick Start & Launch Modes

### Prerequisites
* **OS**: Windows 10 / 11 (x64)
* **Python**: 3.11+ (tested on Python 3.12.5)
* **Browser**: Microsoft Edge or Google Chrome

### Launching

Double-click **`run_project.bat`** (or use the generated `ChessMind AI.lnk` desktop shortcut via `scripts/shortcut.ps1`). On first run, `scripts\setup.ps1` automatically creates `.venv`, installs dependencies from `requirements.txt`, and sets up Stockfish 19.

| Command | Behavior |
| --- | --- |
| `run_project.bat` | Launches **CheckPoint 64** panel docked right, auto-attaching to any open Chess.com Chrome/Edge window |
| `run_project.bat attach` | Panel-only bridge ready to attach (with **App** / **Web** / **Play Bots** / **Play Online** / **Classroom** quick-launch buttons) |
| `run_project.bat desktop` | Opens `https://www.chess.com/play/computer` on the left + CheckPoint 64 panel on the right |
| `run_project.bat web` | Opens `https://www.chess.com/play/computer` in a standard browser window + CheckPoint 64 panel |
| `run_project.bat online` | Opens `https://www.chess.com/play/online` on the left + CheckPoint 64 panel on the right |
| `run_project.bat classroom` | Opens `https://www.chess.com/classroom` on the left + CheckPoint 64 panel on the right |
| `run_project.bat local` | Starts in offline interactive **Simulator** mode |
| `run_project.bat check` | Verifies dependencies, Stockfish 19 binary, and Chrome/Edge detection without starting UI |

---

## NVIDIA AI Configuration

`core/ai.py` calls NVIDIA NIM (`https://integrate.api.nvidia.com/v1/chat/completions`) using `nvidia/nemotron-3.5-lightning-30b-a3b` by default.

Keep API keys outside tracked source files (`config.json` keeps `"nvidia_api_key": ""`):

1. **Gitignored local preferences** (`data/preferences.json`):
   ```json
   {
     "nvidia_api_key": "nvapi-...",
     "nvidia_model": "nvidia/nemotron-3.5-lightning-30b-a3b"
   }
   ```
2. **Environment variable**:
   ```powershell
   $env:NVIDIA_API_KEY = "nvapi-..."
   ```

---

## Project Structure

```text
├── main.py                  # Entry point (web panel launcher + --server, --qt, --smoke, --check)
├── run_project.bat          # Windows launcher (auto-runs setup.ps1 when .venv or Stockfish is missing)
├── config.json              # Default Stockfish, UI, hotkey, and NVIDIA model config
├── requirements.txt         # Runtime and test dependencies
├── icon.ico                 # Multi-resolution Windows app & titlebar icon
├── assets/
│   ├── logo_source.jpg      # Source emblem artwork
│   └── logo.png             # Cutout transparent CheckPoint 64 emblem
├── core/
│   ├── access.py            # Filtered Windows UIA queries + cached board bounding rects
│   ├── ai.py                # Asynchronous NVIDIA NIM coaching client + length/fallback handling
│   ├── coach.py             # Move descriptions, tactical insights, Win% curves, 10-grade classifier
│   ├── config.py            # Config & data path resolution (config.json + data/preferences.json)
│   ├── engine.py            # Thread-safe Stockfish 19 UCI wrapper, ELO & Sacrifice/Dumb strategies
│   ├── external.py          # Page validation, notation/figurine replay, hybrid UIA + OCR sync & healing
│   ├── game.py              # Local game state, FEN/PGN support, history navigation
│   ├── launcher.py          # Chrome/Edge window positioning, icon cache busting, WM_SETICON binding
│   ├── ocr.py               # 2D Chess OCR ONNX inference, FEN reconstruction & step recovery
│   ├── openings.py          # 15 White openings + 20 Black defenses + auto opening detector
│   └── vision.py            # Recognizer, orientation luminance check, animation-settled FrameTracker
├── services/
│   ├── web_server.py        # ThreadingHTTPServer, ChessBridgeService coordinator, grading queue & APIs
│   ├── history.py           # SQLite match storage (data/training.sqlite3)
│   └── windows.py           # Win32 hotkeys & SAPI voice notifications (PyQt6 mode)
├── web/
│   ├── index.html           # CheckPoint 64 single-viewport web UI (Navy/Sapphire/Gold palette)
│   ├── logo.png             # Header & web icon PNG asset
│   └── favicon.ico          # Browser app titlebar icon
├── ui/                      # Optional PyQt6 desktop UI (--qt / --smoke modes)
├── scripts/
│   ├── setup.ps1            # Installs .venv packages and downloads/verifies Stockfish 19
│   ├── resources.py         # Flood-fill cuts out logo_source.jpg -> web/logo.png & all .ico files
│   ├── shortcut.ps1         # Creates workspace & Desktop shortcuts with CheckPoint 64 icon
│   ├── run.ps1              # Runs main.py inside .venv
│   └── build.ps1            # Packages standalone Windows executable via PyInstaller
└── tests/
    ├── conftest.py          # Shared PyQt6 application fixture
    ├── test_chess.py        # Stockfish strategies, ELO calibration, Win% grading & openings tests
    ├── test_launcher.py     # Browser selection, launch flags & CLI check tests
    ├── test_ui.py           # PyQt6 local UI pipeline test
    ├── test_vision.py       # UIA, notation replay, FrameTracker slide-settle, OCR & auto-heal tests
    └── test_web_ui.py       # End-to-end HTTP/JSON server, icon assets, simulator & live sync tests
```

---

## Testing & Verification

Run all checks from the repository root in PowerShell:

```powershell
# Run the full test suite (42 unit & integration tests)
.\.venv\Scripts\python.exe -m pytest -v

# Verify Stockfish 19 binary, ONNX/OpenCV dependencies, and browser detection
.\.venv\Scripts\python.exe main.py --check

# Regenerate transparent logo PNGs & multi-res Windows .ico files from assets/logo_source.jpg
.\.venv\Scripts\python.exe scripts\resources.py

# Refresh Desktop shortcut (Windows PowerShell)
powershell -ExecutionPolicy Bypass -File .\scripts\shortcut.ps1
```
