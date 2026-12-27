# Validation

Tested on Windows 11 x64 with Python 3.12 and Stockfish 19. Run setup first and execute the suite from the project root.

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests
.\run_project.bat check
```

All 30 tests passed in the source checkout. The tests cover these areas.

* Real Stockfish opening analysis, legal multi-line output, forced mate, process shutdown and restart.
* English move instructions, legal transitions, castling, en passant, promotion choices, draw and check states.
* PGN replay, saved history, grading, pause, undo, a Stockfish reply, Black's perspective, duplicate notifications and cancellation of stale results.
* Controlled local board renders in both orientations at 480, 640, 800 and 960 pixels. Recognition rejects incorrect orientation and invalid captures.
* Rejection of unsupported session metadata, desktop and web launch arguments, a paused panel without a local board in attach mode, and a batch startup check from a different directory.

The official Stockfish sf_19 Windows x86-64 universal archive passed SHA-256 verification and UCI initialization. The installer uses the same pinned digest. Windows registered F6 through F11 and rejected duplicate bindings in a separate check. Windows speech synthesized a test sentence silently. Audible speaker output was not assessed.

An earlier local-mode PyInstaller build passed its smoke test. The new default bridge launch path was tested from source. The test suite does not drive a live Chess.com game or confirm that a particular Chess.com theme exposes the accessibility information required for verification. The Google Play Games client is unsupported. The browser bridge remains experimental and pauses whenever verification fails.
