import sqlite3
import json
from collections import Counter

from core.config import DATA


class History:
    def __init__(self, path=DATA / 'training.sqlite3'):
        self.db = sqlite3.connect(path)
        self.db.execute("""CREATE TABLE IF NOT EXISTS games(
        id INTEGER PRIMARY KEY, day TEXT DEFAULT (datetime('now','localtime')),
        mode TEXT, color TEXT, result TEXT, grades TEXT, pgn TEXT)""")

    def record(self, mode, color, result, grades, pgn):
        with self.db:
            self.db.execute("INSERT INTO games(mode,color,result,grades,pgn) VALUES(?,?,?,?,?)",
                            (mode, color, result, json.dumps(grades), pgn))

    def rows(self):
        return self.db.execute("SELECT day,mode,color,result,grades,pgn FROM games ORDER BY id DESC").fetchall()

    def stats(self):
        rows = self.rows()
        marks = [g for row in rows for g in json.loads(row[4])]
        results = Counter("Draw" if r == "1/2-1/2" else
                          "Win" if (r == '1-0') == (c == 'White') else "Loss" for _, _, c, r, *_ in rows)
        counts = Counter(g['quality'] for g in marks)
        avg = sum(g['loss'] for g in marks) / max(len(marks), 1)
        missed = Counter(g['missed'] for g in marks if g['missed']).most_common(4)
        return len(rows), results, counts, avg, missed
