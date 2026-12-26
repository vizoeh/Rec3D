import os
import sys
from pathlib import Path

import cv2
import pytest

os.environ['QT_API'] = 'pyside6'
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


@pytest.fixture(autouse=True)
def read_saved_files(monkeypatch):
    """O programa grava as fotos em segundo plano: os testes esperam antes de conferir o arquivo."""
    import photos
    imread = cv2.imread
    monkeypatch.setattr(cv2, 'imread', lambda *args: photos.flush() or imread(*args))
