"""Trabalhos demorados fora da thread da janela, para ela não congelar."""
import threading

from PySide6.QtCore import QEventLoop, QObject, Qt, Signal
from PySide6.QtWidgets import QProgressDialog

DELAY = 400     # Milissegundos até a barra de progresso aparecer


class _Signals(QObject):
    progress = Signal(int, int)
    finished = Signal()


_running = 0


def is_running():
    return _running > 0


def run(task, parent=None, text="", cancel_text=None):
    """
    Executa task(progress) em outra thread e só retorna quando ela termina, com o resultado
    ou a exceção dela. progress é uma função(feito, total).

    Enquanto isso, a janela continua se redesenhando e mostra o andamento, mas não aceita
    cliques: nada muda por baixo do trabalho. task não pode usar a interface.

    Com cancel_text, a barra aparece logo, com esse botão. Depois do clique, progress passa
    a devolver False, e cabe à task parar.
    """
    global _running
    loop, signals = QEventLoop(), _Signals()
    outcome, cancelled = {}, threading.Event()

    def progress(done, total):
        signals.progress.emit(done, total)
        return not cancelled.is_set()

    def work():
        try:
            outcome['result'] = task(progress)
        except BaseException as error:
            outcome['error'] = error
        signals.finished.emit()

    dialog = QProgressDialog(text, cancel_text, 0, 0, parent)
    dialog.setWindowTitle("Rec3D")
    dialog.setWindowModality(Qt.WindowModal)
    dialog.setWindowFlag(Qt.WindowCloseButtonHint, False)
    dialog.setAutoReset(False)
    dialog.setAutoClose(False)
    dialog.setMinimumDuration(DELAY)
    dialog.canceled.connect(cancelled.set)
    if cancel_text:
        dialog.show()

    def show_progress(done, total):
        if cancelled.is_set():
            return
        dialog.setMaximum(total)
        dialog.setValue(done)

    signals.progress.connect(show_progress)
    signals.finished.connect(loop.quit)
    thread = threading.Thread(target=work, daemon=True)
    _running += 1
    try:
        thread.start()
        loop.exec(QEventLoop.AllEvents if cancel_text else QEventLoop.ExcludeUserInputEvents)
    finally:
        _running -= 1
        dialog.canceled.disconnect()    # Fechar a barra também emite canceled
        dialog.close()
        dialog.deleteLater()
    thread.join()
    if 'error' in outcome:
        raise outcome['error']
    return outcome['result']
