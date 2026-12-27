import os
import sys
import threading

import pytest

if sys.platform.startswith('linux') and not os.environ.get('DISPLAY'):
    pytest.skip('sem tela disponível', allow_module_level=True)

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QProgressDialog

import background


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication(['rec3d'])


def test_janela_continua_viva_durante_o_trabalho(app):
    ticks, release = [], threading.Event()
    timer = QTimer(interval=5)
    timer.timeout.connect(lambda: (ticks.append(background.is_running()), len(ticks) > 5 and release.set()))
    timer.start()

    def task(progress):
        progress(1, 2)
        assert threading.current_thread() is not threading.main_thread()
        return release.wait(10)

    assert background.run(task) is True
    assert all(ticks) and len(ticks) > 5 and not background.is_running()


def test_erro_chega_a_quem_chamou(app):
    def task(progress):
        raise ValueError('ruim')
    with pytest.raises(ValueError, match='ruim'):
        background.run(task)
    assert not background.is_running()


def test_cancelar(app):
    def click():
        dialog = next(w for w in app.topLevelWidgets() if isinstance(w, QProgressDialog) and w.isVisible())
        dialog.canceled.emit()
    QTimer.singleShot(30, click)

    def task(progress):
        wait = threading.Event()
        for i in range(1000):
            if not progress(i, 1000):
                return i
            wait.wait(0.005)
    assert background.run(task, text='x', cancel_text='Cancelar') < 999
