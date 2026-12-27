# ChessMind AI

Windows Stockfish assistant for computer practice, local chess and PGN review. The experimental Chess.com bridge uses the official computer-practice page and keeps recommendations paused until it can verify the game. It does not play moves on Chess.com.

## Quick start

Use Windows x64 with Python 3.11 or newer, the Windows Python launcher and Chrome or Edge. Double-click **run_project.bat** in the project folder. First launch runs the setup script if needed. It downloads the Python dependencies and the official Stockfish engine. The repository excludes generated builds, browser profiles, engine binaries, logs and game history.

| Command | What opens |
| --- | --- |
| `run_project.bat` | Chess.com in a desktop-style Chrome or Edge window alongside the Stockfish panel |
| `run_project.bat web` | The computer-practice page in a regular browser window and the panel |
| `run_project.bat attach` | Just the panel for a browser game already open |
| `run_project.bat local` | Optional offline practice board and panel |
| `run_project.bat check` | Check the environment and engine path without starting the interface |

Choose your side on the panel and select **Connect to computer game** at the standard starting position. The browser bridge requires accessible game controls and has not been confirmed on a live game. The Google Play Games Android client is unsupported. See **Browser practice limits** below.

## Play a first game

1. Run `run_project.bat local` for White against Stockfish. The practice board and assistant are separate, resizable windows. Drag their title bars to position them.
2. Wait for the best move. The small board shows the arrow. The evaluation is in pawns from the selected perspective. Positive values favor that side. Select **Lines** to see the engine continuations.
3. On the large board, click a piece, then a highlighted square. For castling select the king and its destination. Choose the piece when promoting. Only the local opponent moves automatically.
4. After Stockfish replies, read the last move and ChessMind estimate. **Undo** normally returns to your previous turn. **Flip** changes the view without changing the score perspective.
5. Checkmate, automatic draws, a valid draw claim or resignation save a practice game. Open **History** to review the record and export a commented PGN. **Export PGN** on the board also works during play. Starting another session or closing the app discards an unfinished game. Closing either main window exits the application.

## Session options

* **Play Stockfish** uses the full local engine. Choose Black for a computer opening.
* **Self-play** lets you move both sides. Advice follows the turn. Results in history use the side chosen at setup.
* **Set up a position** begins from the current piece placement. Choose a piece and click squares to place it, or choose Erase. After editing, explicitly set the turn, castling rights (for example KQkq), en passant target and counters. A dash declares no rights or target. Only use confirmed values. Invalid positions are rejected.
* **Analyze FEN** accepts all six standard fields. Play variations on the board. Scores follow the side selected at setup even when testing the opponent's replies.
* **Review PGN** accepts one standard game's main line. Open a UTF-8 file or paste a game. Use Back and Next for a fresh analysis at each position. Explore starts a playable variation from that point. A multi-game file opens its first game. The result of a PGN resignation is in its headers. The board remains analyzable.
* **Chess.com computer** is a conditional, experimental read-only bridge. See below. Local modes work without it.

## Browser practice limits

This build has **not been validated against a live Chess.com game**. The installed Google Play Games application has no browser document URL that the bridge can verify. It is unsupported. Local games, position analysis and PGN review are the reliable choices.

For the experimental route, use Chrome or Edge with the English desktop site at https://www.chess.com/play/computer. Choose your actual color, leave it at the bottom and ensure the entire standard initial position is visible. Use **Connect to computer game** or F11, confirm the side and original placement, then return to the browser within five seconds. Keep the game in front and the assistant beside the board. F6 resumes using the last confirmed board. F11 resets tracking to a new opening.

The monitor requires an exact supported HTTPS document, a matching browser title, an active resignation control, a bot indicator and exactly one accessible square chessboard. It uses Windows accessibility metadata and captures just the board rectangle in memory. A title alone is insufficient. No arbitrary desktop crop, browser injection, click automation, cookie or password access is used. No screenshots are uploaded. Application test pictures under logs are renders of the local widgets.

The opening provides templates for the current theme. Confirmation supplies initial rights and side. White pieces must be lighter than Black. The monitor checks color contrast and the selected orientation. It follows changes in physical board bounds and requires stable frames and a unique legal transition. It cannot reconstruct missed moves or infer rights from a midgame image. Board animations, unusual highlights, low contrast, obstructed windows, fast bot openings as White, page updates, or missing accessibility labels can prevent verification. The assistant pauses on uncertainty. There is no bypass. Use **Switch to local practice** or import a completed PGN. A site ending without a visible terminal chess position may not be saved.

## Settings and analysis

The profile selector controls search time. Fast requests 0.5 s, Balanced 1.6 s and Deep 7 s. Balanced uses 0.5 s for the initial standard opening. The default depth target is 18 and Deep adds six plies. Search ends at the first limit reached. Displayed depth, time and up to three lines come from Stockfish. Different runs can give different answers. The player-versus-engine mode uses the same profile for the opponent.

**Settings** controls the depth target, transparency, always-on-top mode, color theme, animation, system sound, Windows speech and global function keys. Default keys are F6 resume, F7 pause, F8 reanalyze, F9 toggle voice, F10 hide or show the panel, and F11 calibrate. Disable individual keys with Off. Registration checks for other global owners. A registered function key can supersede ordinary in-app shortcuts in other programs until ChessMind exits.

The program reads config.json beside the executable. Zero threads means automatic, capped at four. Hash is limited by available RAM with a 16 MB minimum. Set engine to a path for an alternative compatible Stockfish executable. The bundled engine is detected by default. Saved settings in data/preferences.json take precedence. Close the program before editing settings files. The source and packaged builds have separate data directories. Set CHESSMIND_DATA to select a different writable directory. Back up data/training.sqlite3 to preserve completed games.

ChessMind estimates move quality by comparing the previous top score with the next position from the mover's viewpoint. The top move is Best. Other moves losing at most 15, 40, 90 or 200 centipawns are Excellent, Good, Inaccuracy or Mistake respectively. Larger losses are Blunders. Forced mates use extreme scores. The estimates can vary with depth, time and search stability. Only moves with a completed recommendation and a usable follow-up score are graded. Wait for each analysis when playing both sides. Missed themes count identified motifs in preferred lines when the loss exceeds 40 centipawns. These are local coaching estimates.

## Source, setup and build

Use PowerShell from this project on x64 Windows with Python 3.11 or later. The tested interpreter is Python 3.12.

```powershell
.\scripts\setup.ps1
.\scripts\run.ps1
.\.venv\Scripts\python.exe -m pytest -q tests
.\scripts\build.ps1
.\scripts\shortcut.ps1
```

Setup reuses .venv and the engine when present. A fresh setup needs internet for PyPI packages and the official pinned Windows x86-64 universal archive. requirements.lock.txt records the tested package versions. Close ChessMind before rebuilding. The build script moves a previous package to a dated directory under build and copies its saved data to the new package. Avoid running the intermediate executable under build. The desktop shortcut script targets the packaged executable.

Source organization includes core for chess rules, engine, vision and session checks, ui for the controller, dialogs and board, services for SQLite, speech and hotkeys, and scripts for Windows setup and packaging. See THIRD_PARTY.md, licenses and the Stockfish folder for notices and upstream information.

## Troubleshooting

* **Engine offline**. Check data/application.log, the engines/stockfish folder and the configured path. Run setup if the executable is missing. A Stockfish diagnostic about thread count may appear in the log during a successful startup.
* **No response after Pause**. Resume with F6. In an engine game the opponent waits until analysis is resumed.
* **No sound**. Check the sound toggle and Windows notification scheme. Speech requires an installed Windows SAPI voice. Choose an English voice in Windows for English pronunciation.
* **Panel hidden**. Select Panel on the practice board or use the configured shortcut. Check the taskbar for a minimized browser-practice panel.
* **Unsupported session**. Keep the game in the foreground, clear overlays, and check the standard starting position. If verification still fails, use local practice. Do not use assistance in human, rated, tournament or unsupported games.
* **Low memory**. Close other memory-intensive apps or use a smaller hash in configuration. A normal application launch needs no administrator rights.
* **Test evidence**. See VALIDATION.md and logs/pytest.txt. The optional --smoke argument opens the local app, checks a live recommendation, writes smoke.txt and two local widget renders in the data directory, then exits.
