"""Histograma dos tons do volume, com o limiar do modo voxel."""
import numpy as np
from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPolygonF
from PySide6.QtWidgets import QWidget

import theme
from i18n import tr

SAMPLES = 4_000_000     # px lidos no máximo. Acima disso, usa um a cada N nos dois eixos


def tone_histogram(volume, thicknesses, box):
    """
    Fração do volume recortado em cada um dos 256 tons, por camada: (camadas, 256).
    Cada camada pesa conforme a sua espessura dentro do recorte.
    """
    (z0, z1), (y0, y1), (x0, x1) = box
    edges = np.concatenate([[0], np.cumsum(thicknesses)])
    weights = np.clip(np.minimum(edges[1:], z1) - np.maximum(edges[:-1], z0), 0, None)
    layers = np.nonzero(weights)[0]
    step = max(1, int(np.ceil(np.sqrt(len(layers) * (y1 - y0) * (x1 - x0) / SAMPLES))))
    total = np.zeros((len(volume), 256))
    for i in layers:
        total[i] = weights[i] * np.bincount(volume[i, y0:y1:step, x0:x1:step].ravel(), minlength=256)
    return total / total.sum()


class Histogram(QWidget):
    """Arraste para mudar o limiar. moved sai durante o arraste; released, no fim."""
    moved = Signal(int)
    released = Signal()

    def __init__(self):
        super().__init__()
        self.setFixedHeight(theme.px(84))
        self.setCursor(Qt.SizeHorCursor)
        self.setToolTip(tr("Quantidade de cada tom no recorte, do preto ao branco.\n"
                           "Arraste a linha para mudar o limiar."))
        self.values = self.layers = None
        self.own = {}               # Camadas que não seguem a linha: {índice: limiar}
        self.threshold = 128
        self.inverted = False       # Destaca os tons abaixo do limiar

    def set_values(self, layers, own=None):
        """layers: resultado de tone_histogram()."""
        self.layers, self.values, self.own = layers, layers.sum(axis=0), own or {}
        self.update()

    def set_threshold(self, threshold, inverted=None):
        self.threshold = threshold
        if inverted is not None:
            self.inverted = inverted
        self.update()

    def fraction(self):
        """Parte do volume com tom igual ou acima do limiar da sua camada."""
        if self.values is None:
            return 0.0
        return float(self.values[self.threshold:].sum() + sum(
            self.layers[i, own:].sum() - self.layers[i, self.threshold:].sum() for i, own in self.own.items()))

    def paintEvent(self, _):
        c, painter = theme.current, QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        width, base = self.width(), self.height() - theme.px(8)
        painter.fillRect(0, 0, width, base, QColor(c.surface))
        line = self.threshold / 256 * width
        if self.values is not None:
            # Raiz quadrada: sem ela, um tom muito comum esconde todos os outros
            heights = np.sqrt(self.values / max(self.values.max(), 1e-12)) * (base - theme.px(4))
            x = np.arange(256) / 256 * width
            shape = QPolygonF([QPointF(0, base)])
            for left, height in zip(x, heights):
                shape.append(QPointF(left, base - height))
                shape.append(QPointF(left + width / 256, base - height))
            shape.append(QPointF(width, base))
            painter.setPen(Qt.NoPen)
            below, above = (c.accent_text, c.border) if self.inverted else (c.border, c.accent_text)
            for color, start, end in ((below, 0, line), (above, line, width)):
                painter.save()
                painter.setClipRect(int(start), 0, int(np.ceil(end - start)), base)
                painter.setBrush(QColor(color))
                painter.drawPolygon(shape)
                painter.restore()
        # Régua de cinza: mostra a que tom corresponde cada posição
        for i in range(64):
            tone = round(i * 255 / 63)
            painter.fillRect(int(i * width / 64), base + theme.px(3), width // 64 + 2, theme.px(5),
                             QColor(tone, tone, tone))
        painter.fillRect(round(line) - theme.px(2), 0, theme.px(4), self.height(), QColor(theme.MARK_OUTLINE))
        painter.fillRect(round(line) - theme.px(1), 0, theme.px(2), self.height(), QColor(theme.MARK))

    def _drag(self, event):
        self.set_threshold(min(max(int(event.position().x() / self.width() * 256), 0), 255))
        self.moved.emit(self.threshold)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._drag(event)

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.LeftButton:
            self._drag(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.released.emit()
