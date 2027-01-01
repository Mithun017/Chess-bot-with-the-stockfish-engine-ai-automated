"""Legal move descriptions and conservative, position-derived observations."""
import math
import chess

name = chess.square_name


def side(color):
    return "White" if color else "Black"


def describe(board, move, past=False):
    piece = board.piece_at(move.from_square)
    a, b = name(move.from_square), name(move.to_square)
    color = side(piece.color)
    raw_kind = chess.piece_name(piece.piece_type)
    kind = "knight (horse)" if raw_kind == "knight" else raw_kind
    if board.is_castling(move):
        short = board.is_kingside_castling(move)
        flank = 'kingside' if short else 'queenside'
        rank = a[1]
        rook = ('h', 'f') if short else ('a', 'd')
        text = (f"{color} castled {flank}. " if past else f"Castle {flank}. ")
        text += (f"The {color.lower()} king moved" if past else f"Move your {color.lower()} king")
        text += f" from {a} to {b} and the rook from {rook[0]}{rank} to {rook[1]}{rank}"
    else:
        text = f"{color} moved the {kind}" if past else f"Move your {color.lower()} {kind}"
        text += f" from {a} to {b}"
        if board.is_capture(move):
            ep = board.is_en_passant(move)
            victim = "pawn" if ep else chess.piece_name(board.piece_type_at(move.to_square))
            text += (" and captured" if past else " and capture") + f" the {side(not piece.color).lower()} {victim}"
            if ep:
                text += f" on {b[0]}{a[1]} en passant"
        if move.promotion:
            text += (" and promoted" if past else " and promote") + f" it to a {chess.piece_name(move.promotion)}"
    after = board.copy(stack=False)
    after.push(move)
    text += "."
    if after.is_checkmate():
        text += " Checkmate."
    elif after.is_check():
        text += " The opposing king is in check."
    return text


def insight(board, pv):
    move = pv[0]
    enemy = not board.turn
    piece = board.piece_type_at(move.from_square)
    after = board.copy(stack=False)
    after.push(move)
    if after.is_checkmate():
        return "Checkmate", "The king is in check and there is no legal reply."
    if after.is_stalemate():
        return "", "This leaves the opponent without a legal move. The game is drawn."
    if board.is_check():
        return "Check evasion", "This gets your king out of check."
    if board.is_castling(move):
        return "", "Castling brings the rook closer to the center."
    attacks = after.attacks(move.to_square)
    targets = [s for s in attacks if after.color_at(s) == enemy and after.piece_type_at(s) != chess.PAWN]
    if not after.is_pinned(board.turn, move.to_square) and len(targets) >= 2:
        return "Fork", f"The piece on {name(move.to_square)} attacks both {name(targets[0])} and {name(targets[1])}."
    for s in targets:
        if after.is_pinned(enemy, s) and not board.is_pinned(enemy, s):
            return "Pin", f"The {chess.piece_name(after.piece_type_at(s))} on {name(s)} is now pinned to the king."
    if after.is_check():
        return "Check", "The opponent must answer the check."
    for s in targets:
        if not after.is_attacked_by(enemy, s) and not after.is_pinned(board.turn, move.to_square):
            return "Loose piece", f"This attacks the undefended {chess.piece_name(after.piece_type_at(s))} on {name(s)}."
    if board.is_capture(move):
        return "Capture", "This removes an opposing piece. Check the continuation for recaptures."
    center = [name(s) for s in attacks if name(s) in ('d4','e4','d5','e5')]
    if piece in (chess.KNIGHT, chess.BISHOP) and chess.square_rank(move.from_square) == (0 if board.turn else 7) and name(move.to_square)[1] != name(move.from_square)[1]:
        return "", f"This develops your {chess.piece_name(piece)} off the back rank." + (" It attacks " + " and ".join(center) + "." if center else "")
    if center:
        return "", "The piece attacks " + " and ".join(center) + " in the center."
    if name(move.to_square) in ('d4','e4','d5','e5'):
        return "", "This occupies a central square."
    return "", "Preferred line  " + board.variation_san(pv[:5])


def evaluation(cp, mate=None):
    if mate is not None:
        return ("Mate in " if mate > 0 else "Mated in ") + str(abs(mate))
    return f"{cp / 100:+.2f}" if abs(cp) < 99000 else ("Win" if cp > 0 else "Loss")


def position(cp):
    if abs(cp) < 30:
        return "Even position"
    return ("Slight " if abs(cp) < 90 else "Clear " if abs(cp) < 250 else "Decisive ") + ("advantage" if cp > 0 else "disadvantage")


def win_probs(cp, mate=None, wdl=None, same_pov=True):
    """Return (win_pct, draw_pct, loss_pct) integers summing to 100 from the player's POV."""
    if mate is not None:
        return (100, 0, 0) if mate > 0 else (0, 0, 100)
    win_f = 1.0 / (1.0 + math.exp(-0.00368208 * max(-4000, min(4000, cp))))
    draw_f = 0.28 * math.exp(-(cp / 260.0) ** 2)
    cp_w = win_f * (1.0 - draw_f) * 100.0
    cp_d = draw_f * 100.0
    cp_l = max(0.0, 100.0 - cp_w - cp_d)
    if wdl is not None:
        w, d, l = wdl if same_pov else (wdl[2], wdl[1], wdl[0])
        total = max(1, w + d + l)
        wdl_w = 100.0 * w / total
        wdl_d = 100.0 * d / total
        wdl_l = 100.0 * l / total
        wp = round(0.65 * cp_w + 0.35 * wdl_w)
        dp = round(0.65 * cp_d + 0.35 * wdl_d)
    else:
        wp = round(cp_w)
        dp = round(cp_d)
    wp = max(1, min(99, wp))
    dp = max(0, min(99 - wp, dp))
    lp = max(1, 100 - wp - dp)
    if wp + dp + lp != 100:
        dp = max(0, 100 - wp - lp)
    return wp, dp, lp


def outlook_label(win_pct, loss_pct):
    if win_pct >= 75:
        return "Winning position"
    if win_pct >= 60:
        return "Clear advantage"
    if win_pct >= 53:
        return "Slight edge"
    if win_pct <= 25 or loss_pct >= 75:
        return "Critical — defend carefully"
    if win_pct <= 40 or loss_pct >= 60:
        return "Behind — look for counterplay"
    return "Balanced game"


def win_score(wp, dp):
    """Human-friendly win odds (0-100%) blending Stockfish win + half draw probability."""
    return min(100, max(0, round(wp + 0.5 * dp)))


def position_tip(board, pov, cp, mate=None):
    """Return concise plain-English overall guidance distinct from move-level tactics."""
    if mate is not None:
        return ("Finish the checkmate cleanly — double-check opponent replies."
                if mate > 0 else "Stay alert for checks or perpetual draw traps to survive.")
    if board.is_check() and board.turn == pov:
        return "Deal with the check first by blocking, capturing, or moving your king."
    phase = game_phase(board)
    if cp >= 250:
        return "You have a big edge — trade down safely and watch for opponent tricks."
    if cp <= -250:
        return "You are under pressure — keep pieces active and avoid rushing trades."
    if phase == "Opening":
        return "Develop knights and bishops toward the center and protect your king early."
    if phase == "Endgame":
        return "Activate your king toward the center and push passed pawns carefully."
    return "Keep your pieces coordinated and check opponent captures before moving."


_PIECE_VALUES = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9}


def material_summary(board, pov):
    mine = sum(len(board.pieces(pt, pov)) * val for pt, val in _PIECE_VALUES.items())
    theirs = sum(len(board.pieces(pt, not pov)) * val for pt, val in _PIECE_VALUES.items())
    diff = mine - theirs
    if diff == 0:
        return "Material is equal"
    if diff > 0:
        return f"Material: Up {diff} point" + ("s" if diff != 1 else "")
    return f"Material: Down {abs(diff)} point" + ("s" if abs(diff) != 1 else "")


def tactical_badge(board, move, cp, mate=None):
    """Identify brilliant sacrifices, mates, or sharp tactics found by Stockfish."""
    if mate is not None and mate > 0:
        return "Forced Mate"
    after = board.copy()
    after.push(move)
    if after.is_checkmate():
        return "Checkmate"
    piece = board.piece_at(move.from_square)
    moved_val = _PIECE_VALUES.get(piece.piece_type, 0) if piece else 0
    captured = board.piece_at(move.to_square)
    cap_val = _PIECE_VALUES.get(captured.piece_type, 0) if captured else (1 if board.is_en_passant(move) else 0)
    if moved_val >= 3 and after.is_attacked_by(not board.turn, move.to_square) and moved_val > cap_val + 1 and cp >= 150:
        return "Brilliant Sacrifice"
    tag, _ = insight(board, (move,))
    return tag or ("Strong Best Move" if cp >= 120 else "Best Move")


def game_phase(board):
    non_king = sum(
        len(board.pieces(pt, color)) * val
        for color in (chess.WHITE, chess.BLACK)
        for pt, val in _PIECE_VALUES.items()
        if pt != chess.PAWN
    )
    if len(board.move_stack) <= 12 and non_king >= 52:
        return "Opening"
    if non_king <= 24:
        return "Endgame"
    return "Middlegame"


def king_status(board, pov):
    if board.is_check():
        if board.turn == pov:
            return "Alert: Your king is in check!"
        return "Opponent's king is in check"
    ksq = board.king(pov)
    if ksq is None:
        return "King status unknown"
    if board.is_attacked_by(not pov, ksq):
        return "Watch your king safety"
    return "Your king is safe"


MOVE_CATEGORIES = (
    "brilliant",
    "great",
    "best",
    "excellent",
    "good",
    "book",
    "inaccuracy",
    "mistake",
    "miss",
    "blunder",
)


def empty_move_counts():
    """Return a zeroed dictionary for all 10 move classification counters."""
    return {cat: 0 for cat in MOVE_CATEGORIES}


def win_expectancy(cp, mate=None):
    """Expected win probability (0.0-100.0) aligned with Stockfish/Chess.com Win% curves."""
    if mate is not None:
        return 100.0 if mate > 0 else 0.0
    if cp is None:
        return 50.0
    return 100.0 / (1.0 + math.exp(-0.00368208 * max(-4000, min(4000, cp))))


def classify_move(
    board_before,
    played_move,
    best_move,
    best_cp,
    best_mate,
    second_cp,
    after_cp,
    after_mate,
    is_sacrifice=False,
    second_mate=None,
):
    """Classify a single played move using Chess.com-style Win% loss and strict tactical rules."""
    after = board_before.copy(stack=False)
    after.push(played_move)
    w_best = win_expectancy(best_cp, best_mate)
    w_after = 100.0 if after.is_checkmate() else win_expectancy(after_cp, after_mate)
    w_second = win_expectancy(second_cp, second_mate) if second_cp is not None else w_best
    win_loss = 0.0 if played_move == best_move else max(0.0, w_best - w_after)
    best_gap = w_best - w_second if second_cp is not None else 0.0

    # Book: standard first moves (moves 1-2) or recognized main-line opening theory.
    piece = board_before.piece_at(played_move.from_square)
    ply_est = (board_before.fullmove_number - 1) * 2 + (0 if board_before.turn == chess.WHITE else 1)
    in_theory = False
    if 4 <= ply_est < 8:
        from core.openings import _DETECTION_INDEX
        in_theory = (after.board_fen(), after.turn) in _DETECTION_INDEX
    if (
        not after.is_checkmate()
        and (ply_est < 4 or in_theory)
        and not is_sacrifice
        and piece is not None
        and piece.piece_type in (chess.PAWN, chess.KNIGHT, chess.BISHOP, chess.KING)
        and not board_before.is_capture(played_move)
        and not after.is_check()
        and win_loss <= 1.5
        and 42.0 <= w_after <= 62.0
    ):
        return "book"

    # Brilliant: real net sacrifice that was needed/impactful in a non-already-crushing game.
    already_won = w_best >= 90.0 or (best_mate is not None and best_mate > 0) or best_cp >= 350
    if (
        not after.is_checkmate()
        and is_sacrifice
        and not already_won
        and win_loss <= 1.6
        and w_after >= 52.0
        and (second_cp is None or best_gap >= 2.5)
    ):
        return "brilliant"

    # Allowing forced mate from a non-mated position is always a blunder.
    if after_mate is not None and after_mate < 0 and (best_mate is None or best_mate >= 0):
        return "blunder"

    # Great Move: only strong move maintaining a large Win% edge over the 2nd choice.
    trivial_mate = best_mate is not None and best_mate <= 2 and w_second >= 95.0
    if (played_move == best_move or win_loss <= 0.6) and second_cp is not None and best_gap >= 10.0 and not trivial_mate:
        return "great"

    if after.is_checkmate() or played_move == best_move:
        return "best"

    cp_drop = max(0, (best_cp or 0) - (after_cp or 0))
    if cp_drop <= 2 and (best_mate is None or (after_mate is not None and after_mate <= best_mate)):
        return "best"
    if win_loss <= 2.6 or (cp_drop <= 25 and w_after >= 80.0 and (best_mate is None or best_mate > 4)):
        return "excellent"
    if win_loss <= 6.0:
        return "good"

    # Miss: missed a forced mate or clear winning edge while still not outright lost.
    if (w_best >= 80.0 or (best_mate is not None and best_mate > 0)) and win_loss >= 14.0 and 30.0 <= w_after < 82.0:
        return "miss"

    if win_loss <= 10.5:
        return "inaccuracy"
    if win_loss <= 20.0:
        return "mistake"
    return "blunder"


def grade(board, move, line, after):
    before = line.cp
    best = move == line.pv[0]
    loss = 0 if best else max(0, before - after)
    quality = ("Best move" if best else "Excellent move" if loss <= 15 else
               "Good move" if loss <= 40 else "Inaccuracy" if loss <= 90 else
               "Mistake" if loss <= 200 else "Blunder")
    tag, why = insight(board, line.pv)
    return dict(ply=len(board.move_stack), played=board.san(move), best=board.san(line.pv[0]),
                before=before, after=after, loss=loss, quality=quality,
                missed=tag if loss > 40 else '', tip=why if not best else "You found the top line.")
