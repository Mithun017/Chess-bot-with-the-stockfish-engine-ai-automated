"""Template calibration and fail-closed reconstruction from a confirmed start."""
import chess
import cv2
import numpy as np


class Uncertain(ValueError):
    pass


def grid(frame, white):
    h,w = frame.shape[:2]
    if min(h,w) < 240 or abs(h-w)>3:
        raise Uncertain("Board bounds are not square.")
    board = cv2.resize(frame[:,:,:3],(384,384),interpolation=cv2.INTER_AREA)
    squares = {}
    for r in range(8):
        for c in range(8):
            sq = chess.square(c,7-r) if white else chess.square(7-c,r)
            tile = board[48*r:48*r+48,48*c:48*c+48].astype(np.float32)
            edges = np.vstack((tile[1:4,8:40],tile[44:47,8:40]))
            bg = np.median(edges,axis=(0,1))
            mask = np.linalg.norm(tile-bg,axis=2)>20
            mask[:9,:9] = mask[-9:,-9:] = False
            mask[:9,-9:] = mask[-9:,:9] = False
            mask[:2,:] = mask[-2:,:] = mask[:,:2] = mask[:,-2:] = False
            gray = cv2.cvtColor(tile,cv2.COLOR_BGR2GRAY)/255
            squares[sq] = np.stack((mask,mask * gray),axis=-1).astype(np.float32)
    return squares


def distance(a,b):
    return np.abs(a-b).sum()/max(1,a[:,:,0].sum()+b[:,:,0].sum())


class Recognizer:
    def __init__(self, frame, white, initial=None):
        self.white = white
        self.shape = frame.shape[:2]
        start = initial if initial is not None else chess.Board()
        self.templates = {}
        for sq,tile in grid(frame,white).items():
            piece = start.piece_at(sq)
            area = tile[:,:,0].mean()
            if (piece and not .09 < area < .78) or (not piece and area>.065):
                raise Uncertain("Confirm a clear standard opening and recalibrate.")
            if piece:
                self.templates.setdefault(piece.symbol(),[]).append(tile)
        # Require distinguishable sides and internally consistent pawn rows.
        for symbol in 'Pp':
            pawns = self.templates.get(symbol, [])
            if len(pawns) >= 2 and any(distance(pawns[0],p)>.32 for p in pawns[1:]):
                raise Uncertain("Opening pawns are inconsistent.")
        if 'P' in self.templates and 'p' in self.templates and distance(self.templates['P'][0],self.templates['p'][0]) < .15:
            raise Uncertain("Cannot distinguish the two colors.")
        white_bright = [p[:,:,1].sum()/p[:,:,0].sum() for s, ps in self.templates.items() if s.isupper() for p in ps]
        black_bright = [p[:,:,1].sum()/p[:,:,0].sum() for s, ps in self.templates.items() if s.islower() for p in ps]
        if not white_bright or not black_bright or np.mean(white_bright) < np.mean(black_bright) + .12:
            raise Uncertain("Orientation or piece colors disagree. Put your side at the bottom.")
        if self.read(frame) != start.piece_map():
            raise Uncertain("Opening templates are ambiguous.")

    def read(self, frame):
        found = {}
        for sq,tile in grid(frame,self.white).items():
            if tile[:,:,0].mean() < .055:
                continue
            scores = sorted((min(distance(tile,t) for t in samples),symbol)
                            for symbol,samples in self.templates.items())
            if len(scores) < 2 or scores[0][0]>.33 or scores[1][0]-scores[0][0]<.035:
                raise Uncertain("Piece unclear. Check orientation, highlights and theme.")
            found[sq] = chess.Piece.from_symbol(scores[0][1])
        return found


def transition(board, observed):
    if observed == board.piece_map():
        return None
    matches = []
    temp = board.copy(stack=False)
    for move in board.legal_moves:
        temp.push(move)
        if temp.piece_map() == observed:
            matches.append(move)
        temp.pop()
    if len(matches)!=1:
        raise Uncertain("No unique legal move. Restore the last position or restart.")
    return matches[0]


def transition_any(board, observed):
    if observed == board.piece_map():
        return []
    try:
        move = transition(board, observed)
        return [move] if move is not None else []
    except Uncertain:
        pass
    changed = sum(1 for sq in chess.SQUARES if observed.get(sq) != board.piece_at(sq))
    if changed > 8:
        raise Uncertain("Too many squares changed at once.")
    matches = []
    temp = board.copy(stack=False)
    for m1 in board.legal_moves:
        temp.push(m1)
        for m2 in temp.legal_moves:
            temp.push(m2)
            if temp.piece_map() == observed:
                matches.append([m1, m2])
                if len(matches) > 1:
                    temp.pop()
                    temp.pop()
                    raise Uncertain("Ambiguous multi-move transition.")
            temp.pop()
        temp.pop()
    if len(matches) != 1:
        raise Uncertain("No unique legal move. Restore the last position or restart.")
    return matches[0]


def _orientation_by_luminance(frame, board=None):
    start = board if board is not None else chess.Board()
    scores, mismatches = {}, {}
    for white in (True, False):
        try:
            tiles = grid(frame, white)
        except Uncertain:
            return None
        white_lum, black_lum = [], []
        miss = 0
        for sq, tile in tiles.items():
            piece = start.piece_at(sq)
            area_px = float(tile[:, :, 0].sum())
            if piece is None:
                if area_px >= 180:
                    miss += 1
                continue
            if area_px < 30:
                miss += 1
                continue
            lum = float(tile[:, :, 1].sum() / area_px)
            if piece.color == chess.WHITE:
                white_lum.append(lum)
            else:
                black_lum.append(lum)
        mismatches[white] = miss
        scores[white] = float(np.mean(white_lum) - np.mean(black_lum)) if (white_lum and black_lum) else -1.0
    if scores[True] > 0.08 and (scores[False] < -0.08 or mismatches[True] + 2 <= mismatches[False] or scores[True] > scores[False] + 0.18):
        return True
    if scores[False] > 0.08 and (scores[True] < -0.08 or mismatches[False] + 2 <= mismatches[True] or scores[False] > scores[True] + 0.18):
        return False
    return None


def detect_orientation(frame, board=None, strict_only=False):
    results = []
    for white in (True, False):
        try:
            results.append((white, Recognizer(frame, white, board)))
        except Uncertain:
            pass
    if len(results) == 1:
        return results[0]
    if not strict_only:
        detected = _orientation_by_luminance(frame, board)
        if detected is not None:
            return detected, None
    return None, None


def _square_patches(frame, white):
    h, w = frame.shape[:2]
    if min(h, w) < 240 or abs(h - w) > 16:
        raise Uncertain("Board bounds are not square.")
    board = cv2.resize(frame[:, :, :3], (384, 384), interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(board, cv2.COLOR_BGR2GRAY).astype(np.float32)
    norms, energies = {}, {}
    for r in range(8):
        for c in range(8):
            sq = chess.square(c, 7 - r) if white else chess.square(7 - c, r)
            patch = gray[48 * r + 7:48 * r + 41, 48 * c + 7:48 * c + 41]
            std = max(float(patch.std()), 22.0)
            norms[sq] = (patch - patch.mean()) / std
            energies[sq] = float(cv2.Laplacian(patch, cv2.CV_32F).var())
    return norms, energies


def _move_squares(board, move):
    sq = {move.from_square, move.to_square}
    if board.is_en_passant(move):
        sq.add(chess.square(chess.square_file(move.to_square), chess.square_rank(move.from_square)))
    elif board.is_castling(move):
        rank = chess.square_rank(move.from_square)
        if chess.square_file(move.to_square) > chess.square_file(move.from_square):
            sq.update((chess.square(7, rank), chess.square(5, rank)))
        else:
            sq.update((chess.square(0, rank), chess.square(3, rank)))
    return sq


class FrameTracker:
    """Track legal moves between settled board frames across any theme or highlights."""

    def __init__(self, frame, white, board):
        self.white = white
        self.shape = frame.shape[:2]
        self.board = board.copy()
        self._norms, self._energy = _square_patches(frame, white)
        self._pending = None
        self._pending_norms = None
        self._dirty = 0

    def sync(self, frame, white, board):
        self.white = white
        self.shape = frame.shape[:2]
        self.board = board.copy()
        self._norms, self._energy = _square_patches(frame, white)
        self._pending = None
        self._pending_norms = None
        self._dirty = 0

    def _match_moves(self, diffs, curr_energy, thresh):
        hot = {sq for sq, d in diffs.items() if d > thresh}
        if not hot:
            return []
        if len(hot) < 2 or len(hot) > 6:
            return None

        def valid_move_pair(board, move):
            if self._energy[move.from_square] < 15.0:
                return False
            if curr_energy[move.from_square] >= self._energy[move.from_square] * 0.72:
                return False
            if not board.piece_at(move.to_square) and curr_energy[move.to_square] <= max(10.0, self._energy[move.to_square] * 1.15):
                return False
            return True

        candidates = []
        for move in self.board.legal_moves:
            touched = _move_squares(self.board, move)
            if not touched <= hot:
                continue
            max_un = max((diffs[sq] for sq in chess.SQUARES if sq not in touched), default=0.0)
            min_t = min(diffs[sq] for sq in touched)
            if min_t > max(thresh, max_un * 1.25 + 0.08) and valid_move_pair(self.board, move):
                candidates.append((min_t - max_un, [move]))
        if len(candidates) == 1:
            return candidates[0][1]
        if len(candidates) > 1:
            return None

        if len(hot) >= 3:
            two_ply = {}
            temp = self.board.copy(stack=False)
            for m1 in self.board.legal_moves:
                t1 = _move_squares(temp, m1)
                if not (t1 & hot):
                    continue
                temp.push(m1)
                for m2 in temp.legal_moves:
                    touched = t1 | _move_squares(temp, m2)
                    if not touched <= hot:
                        continue
                    max_un = max((diffs[sq] for sq in chess.SQUARES if sq not in touched), default=0.0)
                    min_t = min(diffs[sq] for sq in touched)
                    if min_t > max(thresh, max_un * 1.25 + 0.08):
                        temp.push(m2)
                        key = temp.board_fen()
                        if key not in two_ply:
                            two_ply[key] = [m1, m2]
                        temp.pop()
                temp.pop()
            if len(two_ply) == 1:
                return next(iter(two_ply.values()))
        return None

    def step(self, frame):
        if frame.shape[:2] != self.shape:
            raise Uncertain("Board size changed.")
        curr_norms, curr_energy = _square_patches(frame, self.white)
        diffs = {sq: float(np.mean(np.abs(curr_norms[sq] - self._norms[sq]))) for sq in chess.SQUARES}
        sorted_diffs = sorted(diffs.values())
        if sorted_diffs[32] > 0.40:
            self._pending = None
            self._pending_norms = None
            self._dirty += 1
            if self._dirty >= 3:
                raise Uncertain("Board shifted; re-acquiring board.")
            return None
        self._dirty = 0
        bg_noise = float(np.percentile(sorted_diffs[:56], 80))
        thresh = max(0.45, bg_noise * 2.5 + 0.18)
        matched = self._match_moves(diffs, curr_energy, thresh)
        if matched == []:
            self._pending = None
            self._pending_norms = None
            if sorted_diffs[-1] < 0.18:
                self._norms, self._energy = curr_norms, curr_energy
            return []
        if not matched:
            self._pending = None
            self._pending_norms = None
            return None
        sig = tuple(matched)
        touched = set()
        probe = self.board.copy(stack=False)
        for m in matched:
            touched |= _move_squares(probe, m)
            probe.push(m)
        if self._pending == sig and self._pending_norms is not None:
            settle_delta = max(
                (float(np.mean(np.abs(curr_norms[sq] - self._pending_norms[sq]))) for sq in touched),
                default=0.0,
            )
            if settle_delta > 0.14:
                # Piece animation is still sliding across squares; wait for settled frame.
                self._pending_norms = curr_norms
                return None
            for m in matched:
                self.board.push(m)
            self._norms, self._energy = curr_norms, curr_energy
            self._pending = None
            self._pending_norms = None
            return matched
        self._pending = sig
        self._pending_norms = curr_norms
        return None
