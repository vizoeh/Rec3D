"""
Desfazer e Refazer de tudo o que muda o trabalho: fotos, ordem, alturas, medidas, funções e escala.

Cada passo guarda o estado de antes, que é texto, e um número de versão das fotos. As fotos só são
copiadas quando um tratamento vai mudá-las: digitar uma altura não copia nada. A posição da câmera,
os cortes e o limiar não entram, porque só mudam o que se vê.

Regra do programa: nada desfaz a escala de cinza, só Voltar às originais. Por isso a conversão não é
um passo, e um passo anterior a ela volta com as fotos em cinza.
"""
import json
import os
import shutil
import time
from dataclasses import dataclass

from PySide6.QtCore import QEvent, QObject, QTimer, Signal
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QAbstractSpinBox, QLineEdit

import background
import photos
import workspace
from i18n import mark, tr
from image_processing import apply_grayscale

MAX_STEPS = 50
MAX_BYTES = 2 * 1024 ** 3       # Fotos guardadas em disco. O último passo fica, mesmo se passar disso
CHECK = 300                     # Milissegundos entre uma procura por mudanças e outra
TOGETHER = 2                    # Segundos em que mudanças seguidas da escala são um passo só

GRAYSCALE = "Falha ao converter"
# Nome do passo de cada tratamento, pelo título do erro dele em ImagesArea.work()
LABELS = {
    "Falha ao apagar a imagem": mark("apagar foto"), "Falha ao copiar as fotos": mark("voltar às originais"),
    "Falha ao inverter as cores": mark("inverter cores"), "Falha ao equalizar": mark("equalização"),
    "Falha ao aplicar o desfoque": mark("desfoque"), "Falha ao reduzir": mark("redução"),
    "Falha ao desfazer a redução": mark("desfazer redução"), "Falha ao gravar o alinhamento": mark("alinhamento"),
    "Falha ao recortar": mark("recorte"), "Falha ao mudar o tratamento": mark("tratamento"),
    "Falha ao corrigir a iluminação": mark("iluminação"), "Falha ao mudar o contraste": mark("contraste"),
    "Falha ao mudar o contraste local": mark("contraste local"), "Falha ao remover os riscos": mark("remoção de riscos"),
    "Falha ao limpar os pontos": mark("limpeza de pontos"),
}
SCALE = mark("escala")
FUNCTIONS = mark("medidas e funções")
OTHER = mark("mudança")


@dataclass
class Step:
    state: str          # JSON de MainWindow.editable_state()
    version: int        # Versão das fotos
    label: str = ""     # A mudança que veio depois deste estado
    photo: str = None   # A foto em que ela foi feita
    gray: bool = False  # As fotos guardadas são de antes da conversão para cinza


def describe(before, after):
    """(nome da mudança, foto dela ou None), para uma que não mexeu nas fotos."""
    a, b = json.loads(before), json.loads(after)
    for path, label in (
        (('import', 'order'), mark("ordem das fotos")), (('depth', 'functions'), FUNCTIONS),
        (('depth', 'values'), mark("altura")), (('import', 'measurements'), mark("medida na foto")),
        (('scale',), SCALE), (('depth',), mark("opções das alturas")),
    ):
        x, y = a, b
        for key in path:
            x, y = x[key], y[key]
        if x != y:
            if label == FUNCTIONS:
                x, y = x['photos'], y['photos']
            by_photo = isinstance(x, dict) and path[-1] in ('functions', 'values', 'measurements')
            return label, next((n for n in {**x, **y} if x.get(n) != y.get(n)), None) if by_photo else None
    return OTHER, None


class History(QObject):
    """
    get_state: devolve o estado atual, que pode virar JSON.
    set_state(estado): volta a ele; as fotos já estão no lugar.
    images: a ImagesArea, que chama prepare() e finished() em volta de cada tratamento.
    """
    changed = Signal()
    failed = Signal(str)        # Não foi possível guardar um passo

    def __init__(self, images, get_state, set_state, parent=None):
        super().__init__(parent)
        self.images, self.get_state, self.set_state = images, get_state, set_state
        self.undo_steps, self.redo_steps = [], []
        self.version = self.last_version = 0
        self.state = None           # None: não há fotos abertas
        self.restoring = False
        self.merged_until = 0
        self.photo = None           # A que estava na tela quando o tratamento começou
        images.history = self
        self.timer = QTimer(self, interval=CHECK)
        self.timer.timeout.connect(self.check)
        self.timer.start()

    @staticmethod
    def folder():
        return workspace.root() / 'history'

    def _version_folder(self, version):
        return self.folder() / f'v{version}'

    def _photo_folders(self):
        images = self.images
        return images.stack_dir, images.backup_dir, images.uncropped_dir, images.untreated_dir

    def snapshot(self):
        return json.dumps(self.get_state(), ensure_ascii=False) if self.images.names() else None

    # Registrar

    def clear(self):
        """Outro trabalho foi aberto: não há o que desfazer."""
        self.undo_steps, self.redo_steps = [], []
        self.version = self.last_version = self.last_version + 1
        shutil.rmtree(self.folder(), ignore_errors=True)
        self.state = self.snapshot()
        self.changed.emit()

    def adopt(self, old):
        """Continua a história de outra janela, com o mesmo trabalho e a mesma pasta."""
        old.timer.stop()
        self.undo_steps, self.redo_steps = old.undo_steps, old.redo_steps
        self.version, self.last_version = old.version, old.last_version
        self.state = self.snapshot()

    def check(self):
        """Registra um passo se algo mudou desde a última vez."""
        if self.restoring or background.is_running() or self.state is None:
            return
        new = self.snapshot()
        if new is not None and new != self.state:
            label, photo = describe(self.state, new)
            self._add(label, new, self.version, photo or self.images.current_name())

    def _add(self, label, state, version, photo):
        now = time.monotonic()
        together = (label == SCALE and self.undo_steps and self.undo_steps[-1].label == SCALE
                    and now < self.merged_until and not self.redo_steps)
        self.merged_until = now + TOGETHER
        if not together:
            self.undo_steps.append(Step(self.state, self.version, label, photo))
        self.redo_steps = []
        self.state, self.version = state, version
        self._trim()
        self.changed.emit()

    def prepare(self, error_text):
        """Antes de um tratamento. Devolve o que fazer em segundo plano antes dele."""
        self.check()
        self.photo = self.images.current_name()     # Pode ser a que vai ser apagada
        if self.state is None or error_text == GRAYSCALE:
            return lambda: None
        return self._keep_photos

    def finished(self, error_text):
        """Depois de um tratamento, mesmo se ele falhou: parte das fotos pode ter mudado."""
        new = self.snapshot()
        if self.state is None or new is None:
            return
        old, self.last_version = self.version, self.last_version + 1
        if error_text != GRAYSCALE:
            self._add(LABELS.get(error_text, OTHER), new, self.last_version, self.photo)
            return
        for step in self.undo_steps:
            if step.version == old:
                step.version = self.last_version    # As mesmas fotos, agora em cinza
            else:
                step.gray = True
        self.redo_steps = []
        self.state, self.version = new, self.last_version
        self._trim()
        self.changed.emit()

    # Fotos guardadas

    def _keep_photos(self):
        """Copia as fotos atuais. Roda fora da thread da janela. Uma falha não impede o tratamento."""
        target = self._version_folder(self.version)
        if target.exists():
            return
        partial = target.with_suffix('.tmp')
        try:
            shutil.rmtree(partial, ignore_errors=True)
            photos.flush()
            kept = {}       # As fotos guardadas nunca mudam: uma igual pode ser o mesmo arquivo
            for file in self.folder().glob('v*/*/*'):
                info = file.stat()
                kept[file.parent.name, file.name, info.st_size, info.st_mtime_ns] = file
            jobs = []
            for i, folder in enumerate(self._photo_folders()):
                (partial / str(i)).mkdir(parents=True)
                jobs += [(i, f) for f in folder.iterdir() if f.is_file()]

            def keep(job):
                i, file = job
                info = file.stat()
                same = kept.get((str(i), file.name, info.st_size, info.st_mtime_ns))
                if same is not None:
                    try:
                        os.link(same, partial / str(i) / file.name)
                        return
                    except OSError:     # Nem todo disco aceita dois nomes para um arquivo
                        pass
                shutil.copy2(file, partial / str(i) / file.name)

            photos.for_each(jobs, keep)
            partial.rename(target)
        except OSError as error:
            print(f"Passo não guardado para Desfazer: {error}")
            shutil.rmtree(partial, ignore_errors=True)

    def _load_photos(self, step):
        """Põe de volta as fotos de um passo. Roda fora da thread da janela."""
        source = self._version_folder(step.version)
        photos.flush()      # Uma gravação atrasada cairia por cima delas
        jobs = []
        for i, folder in enumerate(self._photo_folders()):
            names = {f.name for f in (source / str(i)).iterdir()}
            for file in folder.iterdir():
                if file.is_file() and file.name not in names:
                    file.unlink()
            jobs += [(source / str(i) / name, folder / name) for name in names]
        photos.for_each(jobs, lambda job: shutil.copy2(*job))
        if step.gray:
            for folder in self._photo_folders():
                apply_grayscale(folder)

    def _size(self, version):
        return sum(f.stat().st_size for f in self._version_folder(version).glob('*/*'))

    def _trim(self):
        """Tira os passos mais antigos que não cabem e os que ficaram sem as fotos, e apaga as que sobram."""
        steps = self.undo_steps
        for i in range(len(steps) - 1, -1, -1):
            if steps[i].version != self.version and not self._version_folder(steps[i].version).exists():
                if i == len(steps) - 1:
                    self.failed.emit(tr("Não foi possível guardar as fotos: a última mudança não pode ser desfeita."))
                del steps[:i + 1]
                break
        del steps[:-MAX_STEPS]
        sizes = {v: self._size(v) for v in {s.version for s in steps}}
        while len(steps) > 1 and sum(sizes[v] for v in {s.version for s in steps}) > MAX_BYTES:
            del steps[0]
        used = {s.version for s in (*steps, *self.redo_steps)}
        for folder in self.folder().glob('v*'):
            if folder.suffix != '.tmp' and int(folder.name[1:]) not in used:
                shutil.rmtree(folder, ignore_errors=True)

    # Desfazer e refazer

    def undo(self):
        return self._move(back=True)

    def redo(self):
        return self._move(back=False)

    def _move(self, back):
        """Vai um passo para trás ou para a frente. Devolve o nome da mudança, ou None se não há passo."""
        self.check()        # O que acabou de mudar também conta, e esvazia Refazer
        source, target = (self.undo_steps, self.redo_steps) if back else (self.redo_steps, self.undo_steps)
        if not source or background.is_running():
            return None
        step = source[-1]
        here = Step(self.state, self.version, step.label, step.photo)
        self.restoring = True
        try:
            if step.version != self.version:
                def swap(progress):
                    self._keep_photos()
                    if not self._version_folder(self.version).exists():
                        raise OSError(tr("Não há espaço para guardar as fotos atuais."))
                    self._load_photos(step)
                background.run(swap, self.images.window(), tr("Processando as imagens…"))
            source.pop()
            target.append(here)
            if step.gray:       # As fotos já não são as que estão guardadas
                self.last_version += 1
                self.version = self.last_version
            else:
                self.version = step.version
            self.set_state(json.loads(step.state), step.photo)
            self.state = self.snapshot()
            self._trim()
        finally:
            self.restoring = False
        self.changed.emit()
        return step.label


class _SharedUndo(QObject):
    """
    Num campo de texto, Ctrl+Z desfaz primeiro o que está sendo digitado nele. Sem nada a desfazer
    ali, o atalho passa para o programa; o Qt o deixaria parado no campo.
    """

    def eventFilter(self, field, event):
        if event.type() == QEvent.ShortcutOverride:
            edit = field.lineEdit() if isinstance(field, QAbstractSpinBox) else field
            if (event.matches(QKeySequence.Undo) and not edit.isUndoAvailable()
                    or event.matches(QKeySequence.Redo) and not edit.isRedoAvailable()):
                event.ignore()
                return True
        return False


_shared = None


def share_undo(*fields):
    global _shared
    _shared = _shared or _SharedUndo()
    for field in fields:
        field.installEventFilter(_shared)


def share_all(window, apart):
    """apart: a parte da janela cujos campos não entram, porque o que ela muda não é desfeito com as fotos."""
    share_undo(*(field for kind in (QLineEdit, QAbstractSpinBox) for field in window.findChildren(kind)
                 if not apart.isAncestorOf(field)))
