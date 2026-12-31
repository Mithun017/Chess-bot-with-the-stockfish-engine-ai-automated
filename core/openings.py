"""Chess openings catalog, automatic opponent-opening detection, and repertoire move selection."""
from dataclasses import dataclass
import chess


@dataclass(frozen=True)
class OpeningSpec:
    id: str
    name: str
    side: str  # "auto", "white", or "black"
    eco: str
    lines: tuple[tuple[str, ...], ...]
    setup: tuple[str, ...] = ()
    summary: str = ""


OPENINGS: tuple[OpeningSpec, ...] = (
    OpeningSpec(
        id="auto",
        name="Auto (Detect / Stockfish)",
        side="auto",
        eco="",
        lines=(),
        summary="Detects opponent's opening and plays top Stockfish theory.",
    ),
    # ---- White Openings ----
    OpeningSpec(
        id="italian",
        name="Italian Game",
        side="white",
        eco="C50",
        lines=(
            ("e2e4", "e7e5", "g1f3", "b8c6", "f1c4", "f8c5", "c2c3", "g8f6", "d2d3"),
            ("e2e4", "e7e5", "g1f3", "b8c6", "f1c4", "g8f6", "d2d3", "f8e7", "e1g1"),
            ("e2e4", "e7e5", "g1f3", "b8c6", "f1c4", "f8e7", "d2d4"),
        ),
        setup=("e2e4", "g1f3", "f1c4", "c2c3", "d2d3", "e1g1"),
    ),
    OpeningSpec(
        id="ruy_lopez",
        name="Ruy Lopez (Spanish)",
        side="white",
        eco="C60",
        lines=(
            ("e2e4", "e7e5", "g1f3", "b8c6", "f1b5", "a7a6", "b5a4", "g8f6", "e1g1"),
            ("e2e4", "e7e5", "g1f3", "b8c6", "f1b5", "g8f6", "e1g1"),
            ("e2e4", "e7e5", "g1f3", "b8c6", "f1b5", "d7d6", "d2d4"),
        ),
        setup=("e2e4", "g1f3", "f1b5", "e1g1", "c2c3", "d2d4"),
    ),
    OpeningSpec(
        id="scotch",
        name="Scotch Game",
        side="white",
        eco="C44",
        lines=(
            ("e2e4", "e7e5", "g1f3", "b8c6", "d2d4", "e5d4", "f3d4"),
            ("e2e4", "e7e5", "g1f3", "b8c6", "d2d4", "e5d4", "f1c4"),
        ),
        setup=("e2e4", "g1f3", "d2d4", "f3d4", "f1c4", "b1c3"),
    ),
    OpeningSpec(
        id="vienna",
        name="Vienna Game",
        side="white",
        eco="C25",
        lines=(
            ("e2e4", "e7e5", "b1c3", "g8f6", "f2f4"),
            ("e2e4", "e7e5", "b1c3", "b8c6", "f1c4", "g8f6", "d2d3"),
            ("e2e4", "e7e5", "b1c3", "f8c5", "g1f3", "d7d6", "f1c4"),
        ),
        setup=("e2e4", "b1c3", "f1c4", "g1f3", "d2d3"),
    ),
    OpeningSpec(
        id="kings_gambit",
        name="King's Gambit",
        side="white",
        eco="C30",
        lines=(
            ("e2e4", "e7e5", "f2f4", "e5f4", "g1f3", "g7g5", "f1c4"),
            ("e2e4", "e7e5", "f2f4", "f8c5", "g1f3", "d7d6", "b1c3"),
            ("e2e4", "e7e5", "f2f4", "d7d5", "e4d5"),
        ),
        setup=("e2e4", "f2f4", "g1f3", "f1c4"),
    ),
    OpeningSpec(
        id="fried_liver",
        name="Fried Liver Attack",
        side="white",
        eco="C57",
        lines=(
            ("e2e4", "e7e5", "g1f3", "b8c6", "f1c4", "g8f6", "f3g5", "d7d5", "e4d5", "f6d5", "g5f7"),
            ("e2e4", "e7e5", "g1f3", "b8c6", "f1c4", "g8f6", "f3g5", "d7d5", "e4d5", "c6a5", "c4b5"),
        ),
        setup=("e2e4", "g1f3", "f1c4", "f3g5"),
    ),
    OpeningSpec(
        id="queens_gambit",
        name="Queen's Gambit",
        side="white",
        eco="D06",
        lines=(
            ("d2d4", "d7d5", "c2c4", "e7e6", "b1c3", "g8f6", "c1g5"),
            ("d2d4", "d7d5", "c2c4", "c7c6", "g1f3", "g8f6", "b1c3"),
            ("d2d4", "d7d5", "c2c4", "d5c4", "e2e3"),
            ("d2d4", "g8f6", "c2c4", "e7e6", "b1c3"),
        ),
        setup=("d2d4", "c2c4", "b1c3", "g1f3", "e2e3"),
    ),
    OpeningSpec(
        id="london",
        name="London System",
        side="white",
        eco="D02",
        lines=(
            ("d2d4", "d7d5", "c1f4", "g8f6", "e2e3", "e7e6", "g1f3"),
            ("d2d4", "g8f6", "c1f4", "d7d5", "e2e3", "c7c5", "c2c3"),
            ("d2d4", "g8f6", "c1f4", "g7g6", "e2e3", "f8g7", "g1f3"),
        ),
        setup=("d2d4", "c1f4", "e2e3", "g1f3", "c2c3", "b1d2", "f1d3"),
    ),
    OpeningSpec(
        id="jobava",
        name="Jobava London",
        side="white",
        eco="D00",
        lines=(
            ("d2d4", "d7d5", "b1c3", "g8f6", "c1f4", "c7c5", "e2e3"),
            ("d2d4", "g8f6", "b1c3", "d7d5", "c1f4", "e7e6", "e2e3"),
        ),
        setup=("d2d4", "b1c3", "c1f4", "e2e3"),
    ),
    OpeningSpec(
        id="catalan",
        name="Catalan Opening",
        side="white",
        eco="E00",
        lines=(
            ("d2d4", "g8f6", "c2c4", "e7e6", "g2g3", "d7d5", "f1g2"),
            ("d2d4", "d7d5", "c2c4", "e7e6", "g1f3", "g8f6", "g2g3"),
        ),
        setup=("d2d4", "c2c4", "g2g3", "f1g2", "g1f3", "e1g1"),
    ),
    OpeningSpec(
        id="colle",
        name="Colle System",
        side="white",
        eco="D05",
        lines=(
            ("d2d4", "d7d5", "g1f3", "g8f6", "e2e3", "e7e6", "f1d3"),
        ),
        setup=("d2d4", "g1f3", "e2e3", "f1d3", "c2c3", "e1g1"),
    ),
    OpeningSpec(
        id="trompowsky",
        name="Trompowsky Attack",
        side="white",
        eco="A45",
        lines=(
            ("d2d4", "g8f6", "c1g5", "d7d5", "e2e3"),
            ("d2d4", "g8f6", "c1g5", "f6e4", "g5f4"),
        ),
        setup=("d2d4", "c1g5", "e2e3", "b1d2"),
    ),
    OpeningSpec(
        id="english",
        name="English Opening",
        side="white",
        eco="A10",
        lines=(
            ("c2c4", "e7e5", "b1c3", "g8f6", "g2g3", "f8b4", "f1g2"),
            ("c2c4", "c7c5", "b1c3", "b8c6", "g2g3", "g7g6", "f1g2"),
            ("c2c4", "g8f6", "b1c3", "e7e6", "g1f3", "d7d5", "d2d4"),
            ("c2c4", "e7e6", "b1c3", "d7d5", "d2d4"),
        ),
        setup=("c2c4", "b1c3", "g2g3", "f1g2", "g1f3", "e1g1"),
    ),
    OpeningSpec(
        id="reti",
        name="Réti Opening",
        side="white",
        eco="A04",
        lines=(
            ("g1f3", "d7d5", "c2c4", "e7e6", "g2g3", "g8f6", "f1g2"),
            ("g1f3", "c7c5", "c2c4", "b8c6", "g2g3"),
        ),
        setup=("g1f3", "c2c4", "g2g3", "f1g2", "e1g1"),
    ),
    OpeningSpec(
        id="bird",
        name="Bird's Opening",
        side="white",
        eco="A02",
        lines=(
            ("f2f4", "d7d5", "g1f3", "g8f6", "e2e3"),
            ("f2f4", "e7e5", "f4e5", "d7d6", "e5d6", "f8d6", "g1f3"),
        ),
        setup=("f2f4", "g1f3", "e2e3", "b2b3", "c1b2"),
    ),
    # ---- Black Defenses & Gambits ----
    OpeningSpec(
        id="englund",
        name="Englund Gambit",
        side="black",
        eco="A40",
        lines=(
            ("d2d4", "e7e5", "d4e5", "b8c6", "g1f3", "d8e7", "c1f4", "e7b4"),
            ("d2d4", "e7e5", "d4e5", "f8c5", "g1f3", "d7d6"),
            ("d2d4", "e7e5", "e2e3", "e5d4", "e3d4", "d7d5"),
        ),
        setup=("e7e5", "b8c6", "d8e7", "f8b4"),
    ),
    OpeningSpec(
        id="sicilian",
        name="Sicilian Defense",
        side="black",
        eco="B20",
        lines=(
            ("e2e4", "c7c5", "g1f3", "d7d6", "d2d4", "c5d4", "f3d4", "g8f6", "b1c3", "a7a6"),
            ("e2e4", "c7c5", "g1f3", "b8c6", "d2d4", "c5d4", "f3d4", "g8f6", "b1c3", "e7e5"),
            ("e2e4", "c7c5", "b1c3", "b8c6", "g2g3", "g7g6", "f1g2", "f8g7"),
            ("e2e4", "c7c5", "c2c3", "g8f6", "e4e5", "f6d5"),
        ),
        setup=("c7c5", "d7d6", "g8f6", "b8c6"),
    ),
    OpeningSpec(
        id="caro_kann",
        name="Caro-Kann Defense",
        side="black",
        eco="B10",
        lines=(
            ("e2e4", "c7c6", "d2d4", "d7d5", "b1c3", "d5e4", "c3e4", "c8f5"),
            ("e2e4", "c7c6", "d2d4", "d7d5", "e4e5", "c8f5"),
            ("e2e4", "c7c6", "d2d4", "d7d5", "e4d5", "c6d5", "f1d3", "b8c6"),
        ),
        setup=("c7c6", "d7d5", "c8f5", "e7e6"),
    ),
    OpeningSpec(
        id="french",
        name="French Defense",
        side="black",
        eco="C00",
        lines=(
            ("e2e4", "e7e6", "d2d4", "d7d5", "e4e5", "c7c5", "c2c3", "b8c6"),
            ("e2e4", "e7e6", "d2d4", "d7d5", "b1c3", "g8f6"),
            ("e2e4", "e7e6", "d2d4", "d7d5", "e4d5", "e6d5"),
        ),
        setup=("e7e6", "d7d5", "c7c5", "b8c6"),
    ),
    OpeningSpec(
        id="scandinavian",
        name="Scandinavian Defense",
        side="black",
        eco="B01",
        lines=(
            ("e2e4", "d7d5", "e4d5", "d8d5", "b1c3", "d5a5", "d2d4", "g8f6"),
            ("e2e4", "d7d5", "e4d5", "g8f6", "d2d4", "f6d5"),
        ),
        setup=("d7d5", "d8d5", "d5a5", "g8f6"),
    ),
    OpeningSpec(
        id="petrov",
        name="Petrov's Defense",
        side="black",
        eco="C42",
        lines=(
            ("e2e4", "e7e5", "g1f3", "g8f6", "f3e5", "d7d6", "e5f3", "f6e4"),
            ("e2e4", "e7e5", "g1f3", "g8f6", "b1c3", "b8c6"),
        ),
        setup=("e7e5", "g8f6", "d7d6"),
    ),
    OpeningSpec(
        id="philidor",
        name="Philidor Defense",
        side="black",
        eco="C41",
        lines=(
            ("e2e4", "e7e5", "g1f3", "d7d6", "d2d4", "g8f6", "b1c3", "b8d7"),
        ),
        setup=("e7e5", "d7d6", "g8f6", "b8d7"),
    ),
    OpeningSpec(
        id="stafford",
        name="Stafford Gambit",
        side="black",
        eco="C42",
        lines=(
            ("e2e4", "e7e5", "g1f3", "g8f6", "f3e5", "b8c6", "e5c6", "d7c6"),
        ),
        setup=("e7e5", "g8f6", "b8c6"),
    ),
    OpeningSpec(
        id="alekhine",
        name="Alekhine's Defense",
        side="black",
        eco="B02",
        lines=(
            ("e2e4", "g8f6", "e4e5", "f6d5", "d2d4", "d7d6", "g1f3"),
        ),
        setup=("g8f6", "f6d5", "d7d6"),
    ),
    OpeningSpec(
        id="pirc",
        name="Pirc Defense",
        side="black",
        eco="B07",
        lines=(
            ("e2e4", "d7d6", "d2d4", "g8f6", "b1c3", "g7g6", "g1f3", "f8g7"),
        ),
        setup=("d7d6", "g8f6", "g7g6", "f8g7", "e8g8"),
    ),
    OpeningSpec(
        id="modern",
        name="Modern Defense",
        side="black",
        eco="B06",
        lines=(
            ("e2e4", "g7g6", "d2d4", "f8g7", "b1c3", "d7d6"),
            ("d2d4", "g7g6", "c2c4", "f8g7", "b1c3", "d7d6"),
        ),
        setup=("g7g6", "f8g7", "d7d6"),
    ),
    OpeningSpec(
        id="kings_indian",
        name="King's Indian Defense",
        side="black",
        eco="E60",
        lines=(
            ("d2d4", "g8f6", "c2c4", "g7g6", "b1c3", "f8g7", "e2e4", "d7d6", "g1f3", "e8g8"),
            ("c2c4", "g8f6", "b1c3", "g7g6", "g2g3", "f8g7"),
        ),
        setup=("g8f6", "g7g6", "f8g7", "d7d6", "e8g8"),
    ),
    OpeningSpec(
        id="nimzo_indian",
        name="Nimzo-Indian Defense",
        side="black",
        eco="E20",
        lines=(
            ("d2d4", "g8f6", "c2c4", "e7e6", "b1c3", "f8b4", "e2e3", "e8g8"),
            ("d2d4", "g8f6", "c2c4", "e7e6", "b1c3", "f8b4", "d1c2", "e8g8"),
        ),
        setup=("g8f6", "e7e6", "f8b4", "e8g8"),
    ),
    OpeningSpec(
        id="queens_indian",
        name="Queen's Indian Defense",
        side="black",
        eco="E12",
        lines=(
            ("d2d4", "g8f6", "c2c4", "e7e6", "g1f3", "b7b6", "g2g3", "c8b7"),
        ),
        setup=("g8f6", "e7e6", "b7b6", "c8b7", "f8e7"),
    ),
    OpeningSpec(
        id="grunfeld",
        name="Grünfeld Defense",
        side="black",
        eco="D80",
        lines=(
            ("d2d4", "g8f6", "c2c4", "g7g6", "b1c3", "d7d5", "c4d5", "f6d5"),
        ),
        setup=("g8f6", "g7g6", "d7d5", "f8g7"),
    ),
    OpeningSpec(
        id="benoni",
        name="Benoni Defense",
        side="black",
        eco="A60",
        lines=(
            ("d2d4", "g8f6", "c2c4", "c7c5", "d4d5", "e7e6", "b1c3", "e6d5", "c4d5", "d7d6"),
        ),
        setup=("g8f6", "c7c5", "e7e6", "d7d6", "g7g6"),
    ),
    OpeningSpec(
        id="slav",
        name="Slav Defense",
        side="black",
        eco="D10",
        lines=(
            ("d2d4", "d7d5", "c2c4", "c7c6", "g1f3", "g8f6", "b1c3", "d5c4"),
            ("d2d4", "d7d5", "c2c4", "c7c6", "b1c3", "g8f6", "g1f3", "c8f5"),
        ),
        setup=("d7d5", "c7c6", "g8f6", "c8f5"),
    ),
    OpeningSpec(
        id="qgd",
        name="Queen's Gambit Declined",
        side="black",
        eco="D30",
        lines=(
            ("d2d4", "d7d5", "c2c4", "e7e6", "b1c3", "g8f6", "c1g5", "f8e7"),
            ("d2d4", "d7d5", "c2c4", "e7e6", "g1f3", "g8f6", "b1c3", "f8e7"),
        ),
        setup=("d7d5", "e7e6", "g8f6", "f8e7", "e8g8"),
    ),
    OpeningSpec(
        id="dutch",
        name="Dutch Defense",
        side="black",
        eco="A80",
        lines=(
            ("d2d4", "f7f5", "g2g3", "g8f6", "f1g2", "e7e6"),
            ("d2d4", "f7f5", "c2c4", "g8f6", "b1c3", "e7e6"),
        ),
        setup=("f7f5", "g8f6", "e7e6", "f8e7"),
    ),
    OpeningSpec(
        id="budapest",
        name="Budapest Gambit",
        side="black",
        eco="A51",
        lines=(
            ("d2d4", "g8f6", "c2c4", "e7e5", "d4e5", "f6g4", "g1f3", "b8c6"),
        ),
        setup=("g8f6", "e7e5", "f6g4", "b8c6"),
    ),
)

OPENINGS_BY_ID: dict[str, OpeningSpec] = {op.id: op for op in OPENINGS}

# Precomputed position-key lookup: (board_fen, turn) -> next Move for each opening.
_POSITION_INDEX: dict[str, dict[tuple[str, bool], chess.Move]] = {}
# Reverse detector: (board_fen, turn) -> list of matching OpeningSpec IDs (excluding "auto").
_DETECTION_INDEX: dict[tuple[str, bool], list[str]] = {}


def _build_indexes():
    for op in OPENINGS:
        if op.id == "auto":
            continue
        op_map: dict[tuple[str, bool], chess.Move] = {}
        for seq in op.lines:
            b = chess.Board()
            for idx, uci in enumerate(seq):
                try:
                    mv = chess.Move.from_uci(uci)
                except ValueError:
                    break
                if mv not in b.legal_moves:
                    break
                key = (b.board_fen(), b.turn)
                is_op_turn = (op.side == "white" and b.turn == chess.WHITE) or (op.side == "black" and b.turn == chess.BLACK)
                if is_op_turn and key not in op_map:
                    op_map[key] = mv
                b.push(mv)
                if idx >= 1:
                    after_key = (b.board_fen(), b.turn)
                    lst = _DETECTION_INDEX.setdefault(after_key, [])
                    if op.id not in lst:
                        lst.append(op.id)
        _POSITION_INDEX[op.id] = op_map


_build_indexes()


_FAME_ORDER = (
    # Most famous White & Black openings first -> less famous toward the bottom.
    "auto",
    "italian", "sicilian",
    "queens_gambit", "french",
    "london", "caro_kann",
    "ruy_lopez", "qgd",
    "english", "kings_indian",
    "scotch", "scandinavian",
    "vienna", "slav",
    "kings_gambit", "petrov",
    "fried_liver", "englund",
    "catalan", "nimzo_indian",
    "jobava", "grunfeld",
    "reti", "dutch",
    "colle", "pirc",
    "trompowsky", "philidor",
    "bird", "modern",
    "stafford", "alekhine", "benoni", "queens_indian", "budapest",
)
_FAME_RANK = {oid: i for i, oid in enumerate(_FAME_ORDER)}


def catalog():
    """Return UI-friendly metadata list for all openings ordered by popularity (famous first)."""
    ordered = sorted(OPENINGS, key=lambda op: _FAME_RANK.get(op.id, 999))
    return [
        {"id": op.id, "name": op.name, "side": op.side, "eco": op.eco}
        for op in ordered
    ]


def find_book_move(board, opening_id):
    """Return (chess.Move, is_exact_book_bool, OpeningSpec) for the requested opening, or (None, False, None)."""
    op = OPENINGS_BY_ID.get(opening_id or "auto")
    if op is None or op.id == "auto":
        return None, False, None
    want_white = op.side == "white"
    if board.turn != (chess.WHITE if want_white else chess.BLACK):
        return None, False, op
    key = (board.board_fen(), board.turn)
    exact = _POSITION_INDEX.get(op.id, {}).get(key)
    if exact is not None and exact in board.legal_moves:
        return exact, True, op
    # Flexible system setup moves in early opening (first 6 full moves) when out of main line
    if board.fullmove_number <= 6:
        for uci in op.setup:
            mv = chess.Move.from_uci(uci)
            if mv in board.legal_moves:
                return mv, False, op
    return None, False, op


def detect_opening(board, pov_white=True):
    """Detect the current opening on the board and suggest a matching counter-opening if relevant."""
    key = (board.board_fen(), board.turn)
    matches = _DETECTION_INDEX.get(key, [])
    detected_name = ""
    if matches:
        # Prefer the active side's or matching-side named opening
        for oid in matches:
            sp = OPENINGS_BY_ID[oid]
            if (pov_white and sp.side == "black") or (not pov_white and sp.side == "white"):
                detected_name = sp.name
                break
        if not detected_name:
            detected_name = OPENINGS_BY_ID[matches[0]].name

    # First move hints & structural detection if board was scanned without full move stack
    rec_id = ""
    rec_name = ""
    if board.fullmove_number <= 6:
        if not pov_white:
            # User is Black: inspect White's opening pawns/pieces and recommend a fitting defense
            w_pawns = board.pieces(chess.PAWN, chess.WHITE)
            if chess.D4 in w_pawns and chess.C4 in w_pawns:
                detected_name = detected_name or "Queen's Gambit (1. d4 d5 2. c4)"
                rec_id = "slav" if chess.D5 in board.pieces(chess.PAWN, chess.BLACK) else "kings_indian"
            elif chess.D4 in w_pawns and (chess.F4 in board.pieces(chess.BISHOP, chess.WHITE)):
                detected_name = detected_name or "London System"
                rec_id = "kings_indian"
            elif chess.D4 in w_pawns:
                detected_name = detected_name or "Queen's Pawn (1. d4)"
                rec_id = "englund" if chess.E7 in board.pieces(chess.PAWN, chess.BLACK) else "kings_indian"
            elif chess.E4 in w_pawns:
                detected_name = detected_name or "King's Pawn (1. e4)"
                if chess.F3 in board.pieces(chess.KNIGHT, chess.WHITE) and chess.E5 in board.pieces(chess.PAWN, chess.BLACK):
                    rec_id = "petrov"
                elif chess.C5 in board.pieces(chess.PAWN, chess.BLACK):
                    rec_id = "sicilian"
                elif chess.C6 in board.pieces(chess.PAWN, chess.BLACK):
                    rec_id = "caro_kann"
                elif chess.E6 in board.pieces(chess.PAWN, chess.BLACK):
                    rec_id = "french"
                else:
                    rec_id = "sicilian"
            elif chess.C4 in w_pawns:
                detected_name = detected_name or "English Opening (1. c4)"
                rec_id = "kings_indian"
            elif chess.F4 in w_pawns:
                detected_name = detected_name or "Bird's Opening (1. f4)"
                rec_id = "dutch"
            elif chess.F3 in board.pieces(chess.KNIGHT, chess.WHITE):
                detected_name = detected_name or "Réti Opening (1. Nf3)"
                rec_id = "kings_indian"
        else:
            # User is White: detect Black's defense and suggest complementary White attack
            b_pawns = board.pieces(chess.PAWN, chess.BLACK)
            w_pawns = board.pieces(chess.PAWN, chess.WHITE)
            if chess.C4 in w_pawns:
                detected_name = detected_name or "English Opening"
                rec_id = "english"
            elif chess.E4 in w_pawns and chess.E5 in b_pawns:
                detected_name = detected_name or "Open Game (1. e4 e5)"
                rec_id = "italian"
            elif chess.E4 in w_pawns and chess.C5 in b_pawns:
                detected_name = detected_name or "Sicilian Defense"
            elif chess.D4 in w_pawns and chess.F5 in b_pawns:
                detected_name = detected_name or "Dutch Defense"
                rec_id = "london"
            elif chess.D4 in w_pawns and chess.D5 in b_pawns:
                detected_name = detected_name or "Queen's Pawn Game"
                rec_id = "queens_gambit"

    if rec_id and rec_id in OPENINGS_BY_ID:
        rec_name = OPENINGS_BY_ID[rec_id].name
    return {
        "detected": detected_name,
        "recommended_id": rec_id,
        "recommended_name": rec_name,
    }
