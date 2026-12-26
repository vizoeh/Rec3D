"""Lista de camadas, visível nas duas áreas: miniatura, altura, avisos e perfil de espessuras."""
import cv2
from PySide6.QtCore import QPoint, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap, QPolygon
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QStyle,
                               QStyledItemDelegate, QVBoxLayout, QWidget)

import background
import photos
import theme
from i18n import tr
from qt_images import to_qimage

PATH, HEIGHT, WARNING = Qt.UserRole, Qt.UserRole + 1, Qt.UserRole + 2


def thumbnail_images(files, width, height, progress=None):
    """Uma miniatura (QImage) que cabe em width x height por foto. Pode rodar fora da thread da janela."""
    def read(path):
        try:
            img = photos.read(path)
        except ValueError:
            return QImage()
        factor = min(width / img.shape[1], height / img.shape[0])
        size = [max(1, round(side * factor)) for side in img.shape[1::-1]]
        return to_qimage(cv2.resize(img, size, interpolation=cv2.INTER_AREA))

    return photos.for_each(files, read, progress)


def read_thumbnails(files, width, height):
    """As mesmas miniaturas, já como QPixmap, que só pode ser criado na thread da janela."""
    return [QPixmap.fromImage(image) for image in thumbnail_images(files, width, height)]


class LayerDelegate(QStyledItemDelegate):
    def sizeHint(self, option, index):
        return QSize(theme.px(120), theme.px(56))

    def paint(self, painter, option, index):
        c, gap = theme.current, theme.px(8)
        rect = option.rect
        selected = option.state & QStyle.State_Selected
        painter.save()
        if selected:
            painter.fillRect(rect, QColor(c.surface))
            painter.fillRect(QRect(rect.left(), rect.top(), theme.px(3), rect.height()), QColor(theme.MARK))
        elif option.state & QStyle.State_MouseOver:
            painter.fillRect(rect, QColor(c.panel))

        box = QRect(rect.left() + gap, rect.top() + theme.px(6), theme.px(58), theme.px(44))
        thumb = index.data(Qt.DecorationRole)
        if thumb is not None:
            place = QRect(QPoint(0, 0), thumb.deviceIndependentSize().toSize())
            place.moveCenter(box.center())
            painter.drawPixmap(place, thumb)

        warning = index.data(WARNING)
        text = QRect(box.right() + gap, rect.top() + theme.px(9), 0, theme.px(19))
        text.setRight(rect.right() - (theme.px(26) if warning else gap))
        painter.setPen(QColor(c.text))
        font = option.font
        font.setBold(bool(selected))
        painter.setFont(font)
        painter.drawText(text, Qt.AlignVCenter, painter.fontMetrics().elidedText(
            index.data(Qt.DisplayRole), Qt.ElideMiddle, text.width()))
        font.setBold(False)
        painter.setFont(font)
        painter.setPen(QColor(c.muted))
        painter.drawText(text.translated(0, theme.px(19)), Qt.AlignVCenter, index.data(HEIGHT) or tr("sem altura"))

        if warning:
            side = theme.px(15)
            left, top = rect.right() - side - gap, rect.center().y() - side // 2
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(c.warning))
            painter.drawPolygon(QPolygon([QPoint(left + side // 2, top), QPoint(left + side, top + side),
                                          QPoint(left, top + side)]))
            painter.setPen(QPen(QColor(c.frame), theme.px(2)))
            middle = left + side // 2
            painter.drawLine(middle, top + side * 2 // 5, middle, top + side * 3 // 5)
            painter.drawPoint(middle, top + side * 5 // 6)
        painter.restore()


class ZProfile(QWidget):
    """Barra com a espessura de cada camada em proporção. A primeira foto fica em cima."""
    clicked = Signal(int)

    def __init__(self):
        super().__init__()
        self.setFixedWidth(theme.px(20))
        self.setToolTip(tr("Espessura de cada camada, em proporção"))
        self.sizes, self.selected = [], -1

    def show_layers(self, sizes, selected):
        self.sizes, self.selected = sizes, selected
        self.update()

    def spans(self):
        """(topo, base) de cada camada. Camadas muito finas ganham 3 px para continuarem visíveis."""
        total = sum(self.sizes)
        if not total:
            return []
        minimum = min(3, self.height() / len(self.sizes))
        free = self.height() - minimum * len(self.sizes)
        spans, top = [], 0.0
        for size in self.sizes:
            bottom = top + minimum + free * size / total
            spans.append((top, bottom))
            top = bottom
        return spans

    def paintEvent(self, _):
        painter, c = QPainter(self), theme.current
        for i, (top, bottom) in enumerate(self.spans()):
            color = theme.MARK if i == self.selected else (c.layer_a, c.layer_b)[i % 2]
            painter.fillRect(0, round(top), self.width(), max(1, round(bottom) - round(top) - 1), QColor(color))

    def mousePressEvent(self, event):
        for i, (top, bottom) in enumerate(self.spans()):
            if top <= event.y() < bottom:
                self.clicked.emit(i)
                return


class LayerPanel(QFrame):
    selected = Signal(int)
    menu_requested = Signal(QPoint)     # Clique direito em uma foto da lista, em px do monitor

    def __init__(self):
        super().__init__()
        self.setObjectName('side')
        self.setFixedWidth(theme.px(224))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        top = QHBoxLayout()
        top.setContentsMargins(theme.px(12), theme.px(12), theme.px(12), theme.px(8))
        title = QLabel(tr("Camadas"))
        title.setObjectName('title')
        top.addWidget(title)
        top.addStretch()
        layout.addLayout(top)

        body = QHBoxLayout()
        body.setContentsMargins(theme.px(12), 0, 0, theme.px(12))
        body.setSpacing(theme.px(8))
        self.profile = ZProfile()
        body.addWidget(self.profile)
        self.imageList = QListWidget()
        self.imageList.setObjectName('layers')
        self.imageList.setItemDelegate(LayerDelegate(self.imageList))
        self.imageList.setMouseTracking(True)
        self.imageList.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.imageList.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body.addWidget(self.imageList)
        layout.addLayout(body)

        self.imageList.setContextMenuPolicy(Qt.CustomContextMenu)
        self.imageList.customContextMenuRequested.connect(self._on_menu)
        self.imageList.currentRowChanged.connect(self._on_row_changed)
        self.profile.clicked.connect(self.imageList.setCurrentRow)

    def _on_row_changed(self, row):
        self.profile.show_layers(self.profile.sizes, row)
        self.selected.emit(row)

    def _on_menu(self, position):
        item = self.imageList.itemAt(position)
        if item is not None:
            self.imageList.setCurrentItem(item)
            self.menu_requested.emit(self.imageList.viewport().mapToGlobal(position))

    def move_row(self, row, target):
        """Leva uma foto para outra posição e a deixa selecionada, sem reler as fotos."""
        self.imageList.blockSignals(True)
        self.imageList.insertItem(target, self.imageList.takeItem(row))
        self.imageList.setCurrentRow(target)
        self.imageList.blockSignals(False)
        self._on_row_changed(target)

    def row(self):
        return self.imageList.currentRow()

    def paths(self):
        return [self.imageList.item(i).data(PATH) for i in range(self.imageList.count())]

    def set_images(self, files):
        """Refaz a lista e mantém selecionada a mesma posição."""
        # A leitura das fotos também as deixa na memória, prontas para o tratamento e o volume
        ratio = theme.pixel_ratio()
        width, height = round(theme.px(58) * ratio), round(theme.px(44) * ratio)
        images = background.run(lambda progress: thumbnail_images(files, width, height, progress),
                                self.window(), tr("Lendo as fotos…"))
        row = max(self.row(), 0)
        self.imageList.blockSignals(True)
        self.imageList.clear()
        for file, thumbnail in zip(files, map(QPixmap.fromImage, images)):
            item = QListWidgetItem(file.stem)
            item.setData(PATH, str(file))
            thumbnail.setDevicePixelRatio(ratio)
            item.setData(Qt.DecorationRole, thumbnail)
            self.imageList.addItem(item)
        self.imageList.setCurrentRow(min(row, len(files) - 1))
        self.imageList.blockSignals(False)
        self._on_row_changed(self.row())

    def set_details(self, heights, warnings, sizes):
        """Alturas (texto), avisos (texto ou None) e espessuras, uma por foto."""
        for i, (height, warning) in enumerate(zip(heights, warnings)):
            item = self.imageList.item(i)
            item.setData(HEIGHT, height)
            item.setData(WARNING, warning)
            name = item.data(PATH).replace('\\', '/').rsplit('/', 1)[-1]
            item.setToolTip(f"{name}\n{warning}" if warning else name)
        self.profile.show_layers(sizes, self.row())
