import os
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
import pytest
from PyQt6.QtWidgets import QApplication


@pytest.fixture(scope="session")
def qt():
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    return app
