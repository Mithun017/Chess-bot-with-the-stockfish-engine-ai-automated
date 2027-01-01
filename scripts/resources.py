"""Generate CheckPoint 64 brand PNG/ICO icons from assets/logo_source.jpg and collect licenses."""
import os
import shutil
import struct
import sys
from importlib.metadata import distributions
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, str(Path.cwd()))

import cv2
import numpy as np
from PyQt6.QtCore import QBuffer, QIODevice, Qt
from PyQt6.QtGui import QImage
from PyQt6.QtWidgets import QApplication

qt = QApplication([])
LOGO_SOURCE = Path("assets/logo_source.jpg")
_CACHED_BASE = None


def _extract_transparent_emblem() -> np.ndarray:
    """Return tightly cropped square RGBA (uint8) numpy array with clean transparent exterior."""
    global _CACHED_BASE
    if _CACHED_BASE is not None:
        return _CACHED_BASE
    bgr = cv2.imread(str(LOGO_SOURCE), cv2.IMREAD_COLOR)
    if bgr is None:
        raise FileNotFoundError(LOGO_SOURCE)
    h, w = bgr.shape[:2]
    # Sample top-left exterior dark navy tone and build flood-filled exterior mask
    corners = np.array([bgr[0, 0], bgr[0, w - 1], bgr[h - 1, 0], bgr[h - 1, w - 1]], dtype=np.float32)
    bg_color = np.median(corners, axis=0)
    diff = np.linalg.norm(bgr.astype(np.float32) - bg_color, axis=2)
    bg_cand = (diff < 34.0).astype(np.uint8)
    num_labels, labels, _, _ = cv2.connectedComponentsWithStats(bg_cand, connectivity=4)
    ext_labels = {
        int(labels[0, 0]),
        int(labels[0, w - 1]),
        int(labels[h - 1, 0]),
        int(labels[h - 1, w - 1]),
    } - {0}
    exterior = np.isin(labels, list(ext_labels)).astype(np.uint8) * 255
    fg_mask = cv2.bitwise_not(exterior)
    # Feather exterior edge slightly to avoid dark-navy halo fringes
    fg_mask = cv2.erode(fg_mask, np.ones((2, 2), np.uint8), iterations=1)
    fg_mask = cv2.GaussianBlur(fg_mask, (3, 3), 0.7)

    ys, xs = np.where(fg_mask > 16)
    y1, y2 = int(ys.min()), int(ys.max()) + 1
    x1, x2 = int(xs.min()), int(xs.max()) + 1
    crop_bgr = bgr[y1:y2, x1:x2]
    crop_a = fg_mask[y1:y2, x1:x2]
    rgba = cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2RGBA)
    rgba[:, :, 3] = crop_a

    ch, cw = rgba.shape[:2]
    side = max(ch, cw)
    pad = max(4, round(side * 0.04))
    box = side + 2 * pad
    square = np.zeros((box, box, 4), dtype=np.uint8)
    oy = (box - ch) // 2
    ox = (box - cw) // 2
    square[oy:oy + ch, ox:ox + cw] = rgba
    _CACHED_BASE = square
    return square


def render_c64_image(size: int) -> QImage:
    """Resize the extracted CheckPoint 64 emblem cleanly to size x size QImage."""
    base = _extract_transparent_emblem()
    resized = cv2.resize(base, (size, size), interpolation=cv2.INTER_AREA)
    resized = np.ascontiguousarray(resized)
    qimg = QImage(resized.data, size, size, size * 4, QImage.Format.Format_RGBA8888)
    return qimg.copy()


def save_multi_ico(path: Path, sizes=(16, 24, 32, 48, 64, 256)) -> None:
    """Write a crisp Windows multi-resolution PNG-encoded ICO file."""
    blobs = []
    for sz in sizes:
        img = render_c64_image(sz)
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        assert img.save(buf, "PNG")
        blobs.append((sz, bytes(buf.data())))
    path.parent.mkdir(parents=True, exist_ok=True)
    header = struct.pack("<HHH", 0, 1, len(blobs))
    offset = 6 + 16 * len(blobs)
    entries = []
    for sz, data in blobs:
        dim = 0 if sz >= 256 else sz
        entries.append(struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(data), offset))
        offset += len(data)
    path.write_bytes(header + b"".join(entries) + b"".join(d for _, d in blobs))


Path("assets").mkdir(exist_ok=True)
for png_out in (Path("web/logo.png"), Path("assets/logo.png")):
    assert render_c64_image(256).save(str(png_out), "PNG")
for target in (
    Path("icon.ico"),
    Path("assets/chessmind.ico"),
    Path("scripts/chessmind.ico"),
    Path("web/favicon.ico"),
):
    save_multi_ico(target)
licenses = Path('licenses')
licenses.mkdir(exist_ok=True)
for dist in distributions():
    for file in dist.files or ():
        if 'dist-info/' not in str(file) or not any(word in str(file).lower() for word in ['license','copying','notice']):
            continue
        src = dist.locate_file(file)
        target = licenses / dist.name / Path(*file.parts[1:])
        if src.is_file():
            target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(src,target)
shutil.copy2("engines/stockfish/Copying.txt",licenses/"GPL-3.0.txt")
for item in Path(sys.prefix,"Lib","site-packages","cv2").glob("LICENSE*.txt"):
    shutil.copy2(item,licenses/("opencv-"+item.name))
shutil.copy2(Path(sys.base_prefix)/"LICENSE.txt",licenses/"Python.txt")
