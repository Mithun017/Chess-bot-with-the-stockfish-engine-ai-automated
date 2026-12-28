"""Legal move descriptions and conservative, position-derived observations."""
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
