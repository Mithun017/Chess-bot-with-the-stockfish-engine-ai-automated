import io
import chess
import chess.pgn

VERSUS, SELF, EDIT, REVIEW, FEN, BOT = range(6)
MODES = ["Play Stockfish", "Self-play", "Set up a position", "Review PGN", "Analyze FEN", "Chess.com computer"]


def parse_fen(text):
    if len(text.split()) != 6:
        raise ValueError("Enter all six FEN fields, including turn, rights, en passant and counters.")
    b = chess.Board(text)
    if not b.is_valid() or b.fen(en_passant='fen').split()[2] != text.split()[2]:
        raise ValueError("Invalid position. Check kings, pawns, checks and special rights.")
    return b


def read_pgn(text):
    game = chess.pgn.read_game(io.StringIO(text.lstrip('\ufeff')))
    if game is None or game.errors or not game.board().is_valid() or not any(game.mainline_moves()):
        raise ValueError("No valid game found. Supply one standard game with legal moves.")
    if type(game.board()) is not chess.Board or game.board().chess960:
        raise ValueError("Only standard chess games are supported.")
    board = game.board()
    for m in game.mainline_moves():
        if not board.is_legal(m):
            raise ValueError("Illegal PGN move.")
        board.push(m)
    return game


class Game:
    def __init__(self, mode=VERSUS, color=True, initial=None, review=None):
        self.mode, self.color = mode, color
        self.review = review
        self.moves = list(review.mainline_moves()) if review else []
        self.board = review.board() if review else (initial if initial is not None else chess.Board()).copy()
        self.grades = []
        self.result = None
        self.saved = False

    @property
    def pov(self):
        return self.board.turn if self.mode == SELF else self.color

    @property
    def opponent(self):
        return self.mode in (VERSUS, BOT) and self.board.turn != self.color

    def go(self, n):
        n = max(0, min(n, len(self.moves)))
        while len(self.board.move_stack) > n:
            self.board.pop()
        while len(self.board.move_stack) < n:
            self.board.push(self.moves[len(self.board.move_stack)])

    def undo(self):
        if not self.board.move_stack or self.saved:
            return
        self.board.pop()
        if self.mode == VERSUS and self.opponent and self.board.move_stack:
            self.board.pop()
        self.grades = [g for g in self.grades if g["ply"] < len(self.board.move_stack)]

    def pgn(self):
        if self.review:
            return str(self.review)
        game = chess.pgn.Game.from_board(self.board)
        game.headers["Event"] = "ChessMind • " + MODES[self.mode]
        game.headers["White"] = game.headers["Black"] = "Local"
        if self.mode in (VERSUS, BOT):
            game.headers["White" if self.color else "Black"] = "Player"
            game.headers["Black" if self.color else "White"] = "Stockfish" if self.mode == VERSUS else "Computer"
        game.headers["Result"] = self.result or self.board.result()
        marks = {g['ply']: g for g in self.grades}
        for index, node in enumerate(game.mainline()):
            if index in marks:
                g = marks[index]
                node.comment = f"ChessMind: {g['quality']}. Best {g['best']}, loss {g['loss']} cp."
        return str(game)
