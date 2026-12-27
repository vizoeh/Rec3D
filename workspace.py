"""
Pastas de trabalho da janela aberta.

Cada janela do programa tem as suas. A primeira usa Documentos/Rec3D; se ela já está em
uso, a segunda usa Documentos/Rec3D/janela 2, e assim por diante. Assim, abrir o programa
de novo não apaga as fotos em que a outra janela está trabalhando.
"""
import shutil
from itertools import count
from pathlib import Path

from PySide6.QtCore import QLockFile

from i18n import tr

LOCK_NAME = 'em_uso.lock'

_root = None
_lock = None        # Enquanto existir, a pasta pertence a esta janela


def base():
    """Pasta comum a todas as janelas: preferências, imagens de exemplo e assets."""
    return Path.home() / 'Documents' / 'Rec3D'


def root():
    """Pasta com as fotos de trabalho desta janela."""
    return _root or base()


def _try_lock(folder):
    lock = QLockFile(str(folder / LOCK_NAME))
    # Sem prazo: a trava só é ignorada se o programa que a criou não está mais aberto
    lock.setStaleLockTime(0)
    if lock.tryLock(0):
        return lock
    if lock.error() == QLockFile.LockFailedError:
        return None
    raise OSError(tr("Sem permissão para usar a pasta {folder}", folder=folder))


def claim():
    """Reserva a primeira pasta livre para esta janela e a devolve."""
    global _root, _lock
    release()
    for number in count(1):
        folder = base() if number == 1 else base() / f'janela {number}'
        folder.mkdir(parents=True, exist_ok=True)
        _lock = _try_lock(folder)
        if _lock:
            _root = folder
            _remove_unused()
            return folder


def release():
    global _root, _lock
    if _lock:
        _lock.unlock()
    _root = _lock = None


def _remove_unused():
    """Apaga as pastas de janelas extras que já foram fechadas."""
    for folder in base().glob('janela *'):
        if folder == _root:
            continue
        lock = _try_lock(folder)
        if lock:
            lock.unlock()
            shutil.rmtree(folder, ignore_errors=True)
