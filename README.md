# ChessMind AI (Stockfish Bridge + NVIDIA AI)

A Windows desktop chess assistant combining **Stockfish 19** tactical analysis, **NVIDIA NIM** natural-language move coaching, and a real-time **Chrome / Edge Chess.com bridge**. It reads the live game directly from your browser using Windows UI Automation and lightweight board frame tracking, auto-detects whether you are playing White or Black, rotates the recommendation board to match your side, and displays a compact, distraction-free overlay panel. It is strictly read-only and never clicks or plays moves on Chess.com.

---

## Architecture & Flow

```text
Chrome / Edge (Chess.com)
   │
   ├──► core/access.py (Filtered Windows UIA + cached board bounds)
   │       └─► core/external.py (0.05s Monitor: page validation + notation parser)
   │
   ├──► core/vision.py (FrameTracker + detect_orientation)
   │       ├─► Auto-detects White / Black perspective & rotates mini-board
   │       └─► Tracks 1-ply / 2-ply legal moves across textured themes & highlights
   │
   ▼
ui/controller.py
   ├─► core/engine.py (Stockfish 19 UCI search -> Best move, SAN, eval bar, grade)
   └─► core/ai.py     (NVIDIA NIM Advisor -> 1–2 sentence strategic coaching note)
   ▼
ui/windows.py (Compact Stockfish bridge panel: Best Move + Last Move)
```

1. **Window & Page Detection (`core/external.py`, `core/access.py`)**:
   - `_find_chess_window()` locates your active visible **Chrome** (`chrome.exe`) or **Edge** (`msedge.exe`) Chess.com window—even when you click on the **Stockfish bridge** panel—preventing self-focus disconnects.
   - `page_type()` supports:
     - **Play Online**: `/play`, `/play/online/*`, `/game/<id>`, `/game/live/<id>`, `/game/daily/<id>`
     - **Play Bots**: `/play/computer`
     - **Classroom**: `/classroom` and `/classroom/<room>`
2. **Real-Time Hybrid Tracking (`0.05s` loop)**:
   - Filtered UIA queries (`Button`, `Text`, `Hyperlink`, `TabItem`, `CheckBox`, `RadioButton`, `ListItem`, `DataItem`) avoid scanning thousands of unrelated DOM nodes.
   - `FrameTracker` captures only the chessboard rectangle in memory (`mss`), subtracts per-square mean luminance to ignore last-move square highlights, checks Laplacian edge energy, and confirms settled 1-ply/2-ply legal moves across two consecutive frames to ignore slide/drag animations.
   - `_orientation_by_luminance()` detects whether White or Black pieces are at the bottom on any board theme and automatically flips the mini-board, perspective, and Stockfish analysis.
3. **Stockfish + NVIDIA AI Coaching (`core/engine.py`, `core/ai.py`)**:
   - Stockfish evaluates the position first (`Fast` profile: `0.23 s` / depth `18`) and immediately updates the arrow, move coordinates (`From → To`), evaluation score/bar, and move instruction.
   - In parallel, `Advisor` sends the FEN, recent SAN moves, Stockfish's best move, evaluation, and top continuation to NVIDIA NIM (`nvidia/nemotron-3.5-lightning-30b-a3b` with thinking disabled) to provide a concise 1–2 sentence strategic explanation. If offline or unconfigured, it seamlessly falls back to local tactical insights (`core/coach.py`).

---

## Quick Start

### Prerequisites
* **OS**: Windows 10 / 11 (x64)
* **Python**: 3.11 or newer (tested on Python 3.12.5)
* **Browser**: Google Chrome or Microsoft Edge

### Launch Commands

Double-click **`run_project.bat`** or run it from PowerShell / Command Prompt. On first launch, it automatically runs `scripts\setup.ps1` to create `.venv`, install Python dependencies, and download the pinned Stockfish 19 Windows x64 binary.

| Command | Behavior |
| --- | --- |
| `run_project.bat` | Launches the compact **Stockfish bridge** panel in `attach` mode and auto-connects to an open Chrome/Edge Chess.com game |
| `run_project.bat attach` | Explicit `attach` mode (panel only, auto-syncs to open Chess.com window) |
| `run_project.bat online` | Opens `https://www.chess.com/play/online` in Chrome/Edge alongside the panel |
| `run_project.bat desktop` | Opens `https://www.chess.com/play/computer` in a `--app` window alongside the panel |
| `run_project.bat web` | Opens `https://www.chess.com/play/computer` in a regular browser window alongside the panel |
| `run_project.bat classroom` | Opens `https://www.chess.com/classroom` alongside the panel |
| `run_project.bat local` | Opens the offline local practice board (`Practice` window) and assistant panel |
| `run_project.bat check` | Verifies dependencies, Stockfish binary, and detected Chrome/Edge path without starting the UI |

---

## Panel Interface

The **Stockfish bridge** window keeps only the essential real-time readout:

* **Status Header**: Displays Stockfish connection state, live game state (`● Your turn · Best move ready`, `● Waiting for White/Black`, or `● Waiting for Chess.com`), detected mode (`Play Online`, `Play Bots`, `Classroom`), your detected color, and current move number.
* **BEST MOVE Card**:
  * **Mini-board**: Automatically oriented to your color (White or Black at the bottom) with a blue move arrow.
  * **Move & Score**: Piece icon, SAN notation (e.g., `Nf3`), square transition (`G1 → F3`), centipawn/mate score, and advantage bar.
  * **Instruction & AI Insight**: Plain-English move instruction combined with NVIDIA AI strategic reasoning (or local tactical insight).
* **LAST MOVE Card**: Shows the latest move played and Stockfish's move quality estimate (`Best move`, `Excellent move`, `Good move`, `Inaccuracy`, `Mistake`, `Blunder`) with centipawn loss when a prior recommendation was available.
* **Footer**: Displays Stockfish search depth, search time, and position assessment (`Even position`, `Slight advantage`, etc.).

---

## NVIDIA AI Configuration

The NVIDIA NIM integration (`core/ai.py`) connects to `https://integrate.api.nvidia.com/v1/chat/completions` using `nvidia/nemotron-3.5-lightning-30b-a3b` by default.

Keep your API key out of tracked files (`config.json` has `"nvidia_api_key": ""`). Provide it using either:

1. **Gitignored local preferences** (`data/preferences.json`):
   ```json
   {
     "nvidia_api_key": "nvapi-..."
   }
   ```
2. **Environment variable**:
   ```powershell
   $env:NVIDIA_API_KEY = "nvapi-..."
   ```

Optional keys in `config.json` or `data/preferences.json`:
* `nvidia_model`: NVIDIA NIM model ID (default: `"nvidia/nemotron-3.5-lightning-30b-a3b"`)
* `nvidia_api_key`: API key override (takes precedence over `NVIDIA_API_KEY`)

---

## Configuration, Hotkeys & Grading

Default settings are stored in `config.json` and overridden by `data/preferences.json` (or the directory pointed to by `CHESSMIND_DATA`):

| Setting | Default | Description |
| --- | --- | --- |
| `mode` | `"Fast"` | Search profile: `"Fast"` (`0.23s`), `"Balanced"` (`1.6s`), `"Deep"` (`7.0s`, +6 depth) |
| `depth` | `18` | Target Stockfish depth |
| `threads` | `0` | `0` = auto (up to 4 threads) |
| `hash` | `256` | Hash table size in MB (bounded by available RAM, min 16 MB) |
| `sound` / `voice` | `true` / `false` | Windows notification sound and SAPI text-to-speech |
| `animations` | `true` | Opacity fade-in on new best moves |
| `top` | `false` | Always-on-top flag (always enabled in Chess.com bridge mode) |
| `keys` | `[6, 7, 8, 9, 10, 11]` | Global Windows hotkeys: `F6` Resume, `F7` Pause, `F8` Reanalyze, `F9` Toggle voice, `F10` Show/hide panel, `F11` Calibrate (`0` disables a slot) |

### Move Quality Grading (`core/coach.py`)
* **Best move**: Top Stockfish choice (`0` cp loss)
* **Excellent move**: `≤ 15` cp loss
* **Good move**: `≤ 40` cp loss
* **Inaccuracy**: `≤ 90` cp loss
* **Mistake**: `≤ 200` cp loss
* **Blunder**: `> 200` cp loss

Completed local, Stockfish-versus, and non-classroom bridge games are saved to `data/training.sqlite3`.

---

## Project Structure

```text
├── main.py                  # CLI entry point (--attach, --online, --desktop, --web, --classroom, --local, --check, --smoke)
├── run_project.bat          # Windows launcher (auto-runs setup if .venv or Stockfish is missing)
├── config.json              # Default Stockfish, UI, hotkey, and NVIDIA model settings
├── requirements.txt         # Core Python dependencies
├── requirements.lock.txt    # Pinned tested package versions
├── core/
│   ├── access.py            # Filtered Windows UIA queries and cached board rectangle detection
│   ├── ai.py                # Asynchronous NVIDIA NIM Advisor combined with Stockfish PV/eval
│   ├── coach.py             # Plain-English move descriptions, tactical motifs, and move grading
│   ├── config.py            # Settings loader (config.json + data/preferences.json) and engine path resolution
│   ├── engine.py            # Thread-safe Stockfish UCI worker with cancellation
│   ├── external.py          # Chess.com page verification, notation parser, Monitor thread, and hybrid sync
│   ├── game.py              # Game state, PGN/FEN parsing, undo/review navigation
│   ├── launcher.py          # Chrome/Edge window discovery and launch arguments
│   └── vision.py            # Recognizer, FrameTracker (frame-diff legal move tracker), and auto orientation
├── services/
│   ├── history.py           # SQLite game history and statistics (data/training.sqlite3)
│   └── windows.py           # Global Win32 hotkeys (F6–F11), notification sound, and SAPI speech
├── ui/
│   ├── board.py             # Custom PyQt6 chessboard widget and piece SVG/pixmap renderer
│   ├── controller.py        # Application state machine wiring Monitor, Engine, Advisor, and UI
│   ├── dialogs.py           # Local mode dialogs (Session setup, Board Editor, History Dashboard, Settings)
│   ├── widgets.py           # Dark/light stylesheet and layout helpers
│   └── windows.py           # Compact Panel (Stockfish bridge) and local Practice window
├── scripts/
│   ├── setup.ps1            # Creates .venv, installs packages, verifies/extracts Stockfish 19
│   ├── run.ps1              # Runs main.py inside .venv
│   ├── build.ps1            # Packages Windows onedir executable via PyInstaller into dist/
│   ├── resources.py         # Generates assets/chessmind.ico
│   └── shortcut.ps1         # Creates a Windows desktop shortcut for the packaged build
└── tests/
    ├── conftest.py          # Shared QApplication fixture
    ├── test_chess.py        # Engine search, PGN/FEN, grading, history, and NVIDIA Advisor payload tests
    ├── test_launcher.py     # Browser selection, startup args, attach mode, and batch check tests
    ├── test_ui.py           # End-to-end local GUI & engine lifecycle test
    └── test_vision.py       # Page verification, notation parsing, Recognizer, orientation, and FrameTracker tests
```

---

## Development, Testing & Packaging

Run commands from the project root in PowerShell:

```powershell
# 1. Setup virtual environment and Stockfish 19
.\scripts\setup.ps1

# 2. Run the full test suite (33 tests)
.\.venv\Scripts\python.exe -m pytest

# 3. Verify environment, Stockfish, and browser detection
.\run_project.bat check

# 4. Run headless UI + engine smoke check (outputs data/smoke.txt and widget PNGs)
.\.venv\Scripts\python.exe main.py --smoke

# 5. Build standalone Windows package (dist/ChessMind AI/ChessMind AI.exe)
.\scripts\build.ps1
```

---

## Troubleshooting

* **Moves stop updating after a piece move or theme texture**: Close any previously running **Stockfish bridge** window and relaunch with `run_project.bat`. Keep the Chess.com board unobstructed (do not overlap it with other windows). Check `data/application.log` for diagnostics.
* **Wrong perspective (White vs Black)**: Ensure the entire 8×8 chessboard is visible and unobstructed. Orientation is detected automatically from piece luminance; press `F11` to force recalibration if needed.
* **AI explanation falls back to short tactical notes**: Verify `nvidia_api_key` is set in `data/preferences.json` (or `NVIDIA_API_KEY` env var) and you have internet access to `integrate.api.nvidia.com`. Stockfish recommendations continue working offline.
* **Engine offline**: Check `data/application.log` and ensure `engines/stockfish/stockfish-windows-x86-64-universal.exe` exists (re-run `.\scripts\setup.ps1` if missing).
* **Local practice modes**: Run `run_project.bat local` to access the full offline practice board, board editor, PGN reviewer, and game history dashboard.
