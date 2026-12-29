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


def detect_orientation(frame, board=None):
    results = []
    for white in (True, False):
        try:
            results.append((white, Recognizer(frame, white, board)))
        except Uncertain:
            pass
    if len(results) == 1:
        return results[0]
    return None, None
