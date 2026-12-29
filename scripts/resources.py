"""Generate the application icon and collect installed license notices."""
import os
import sys
from pathlib import Path
import shutil
from importlib.metadata import distributions

os.environ['QT_QPA_PLATFORM'] = 'offscreen'
sys.path.insert(0,str(Path.cwd()))
from PyQt6.QtWidgets import QApplication
from ui.board import icon
qt = QApplication([])
Path('assets').mkdir(exist_ok=True)
assert icon('n',True,256).pixmap(256,256).save("assets/chessmind.ico","ICO")
assert icon('n',True,256).pixmap(256,256).save("icon.ico","ICO")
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
