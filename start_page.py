"""Tela inicial: novo projeto, abrir, exemplo e projetos recentes."""
import base64
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QSize, Qt, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

import pointer
import preferences
import theme
from i18n import tr


def encode_thumbnail(pixmap):
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.WriteOnly)
    pixmap.save(buffer, 'JPG', 85)
    return base64.b64encode(bytes(data)).decode()


def describe(info):
    """Resumo do projeto no idioma atual. info: {'images', 'heights'}, ou o texto pronto de versões anteriores."""
    if not isinstance(info, dict):
        return info or ""
    images, heights = info.get('images', 0), info.get('heights', 0)
    if not heights:
        return tr("{n} imagens, sem alturas", n=images)
    if heights == images:
        return tr("{n} imagens, alturas completas", n=images)
    return tr("{n} imagens, {heights} alturas", n=images, heights=heights)


class StartPage(QWidget):
    new_project = Signal()
    open_project = Signal()
    open_example = Signal()
    open_recent = Signal(str)

    def __init__(self):
        super().__init__()
        self.setObjectName('start')
        self.setAttribute(Qt.WA_StyledBackground)
        outer = QHBoxLayout(self)
        outer.addStretch(1)

        left = QVBoxLayout()
        left.setSpacing(theme.px(12))
        left.addStretch()
        brand = QHBoxLayout()
        brand.setSpacing(theme.px(14))
        self.logo = QLabel()
        brand.addWidget(self.logo)
        name = QLabel("Rec3D")
        name.setObjectName('appName')
        brand.addWidget(name)
        brand.addStretch()
        left.addLayout(brand)
        text = QLabel(tr("Escolha a pasta com as fotos das camadas. As fotos originais não são alteradas."))
        text.setWordWrap(True)
        text.setFixedWidth(theme.px(360))
        left.addWidget(text)
        self.newButton = QPushButton(tr("Novo projeto a partir de uma pasta…"))
        self.newButton.setObjectName('primary')
        self.openButton = QPushButton(tr("Abrir projeto…"))
        self.exampleButton = QPushButton(tr("Abrir as imagens de exemplo"))
        for button, signal in ((self.newButton, self.new_project), (self.openButton, self.open_project),
                               (self.exampleButton, self.open_example)):
            button.setMinimumHeight(theme.px(40))
            button.clicked.connect(lambda _, s=signal: s.emit())
            left.addWidget(button)
        note = QLabel(tr("As fotos entram na ordem do nome: use 00, 01, 02…"))
        note.setObjectName('muted')
        left.addWidget(note)
        left.addStretch()
        outer.addLayout(left)
        outer.addSpacing(theme.px(64))

        right = QVBoxLayout()
        right.setSpacing(theme.px(8))
        right.addStretch()
        title = QLabel(tr("Projetos recentes"))
        title.setObjectName('title')
        right.addWidget(title)
        self.recent = QVBoxLayout()
        self.recent.setSpacing(theme.px(8))
        right.addLayout(self.recent)
        right.addStretch()
        outer.addLayout(right)
        outer.addStretch(1)
        self.apply_theme()
        self.refresh()

    def apply_theme(self):
        self.logo.setPixmap(theme.logo(theme.px(64)))

    def refresh(self):
        while self.recent.count():
            widget = self.recent.takeAt(0).widget()
            widget.hide()
            widget.deleteLater()
        items = preferences.load()['recent']
        for item in items:
            path = Path(item['path'])
            button = QPushButton(f"{path.stem}\n{describe(item.get('info'))}")
            button.setObjectName('recent')
            pointer.make_clickable(button)
            button.setFixedWidth(theme.px(380))
            button.setToolTip(str(path))
            pixmap = QPixmap()
            if pixmap.loadFromData(base64.b64decode(item.get('thumbnail') or ''), 'JPG'):
                button.setIcon(QIcon(pixmap))
                button.setIconSize(QSize(theme.px(64), theme.px(48)))
            button.clicked.connect(lambda _, p=item['path']: self.open_recent.emit(p))
            self.recent.addWidget(button)
        if not items:
            empty = QLabel(tr("Os projetos que você salvar aparecem aqui."))
            empty.setObjectName('muted')
            empty.setFixedWidth(theme.px(380))
            self.recent.addWidget(empty)
