"""
Gráficos e fotos do relatório, desenhados para papel branco: não seguem o modo escuro do programa.

As imagens saem no tamanho em px da página impressa (report.DPI), para as letras terem o mesmo tamanho das do texto.
"""
import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter, QPen

from formatting import significant
from i18n import decimal, tr
from pores import size_classes

INK, MUTED, GRID, FILL = '#1b2321', '#505a56', '#dfe3e1', '#0b5563'
HEIGHT = 0.5            # Altura do gráfico em relação à largura
TICKS = 5


def canvas(width, height):
    image = QImage(round(width), round(height), QImage.Format_RGB32)
    image.fill(Qt.white)
    return image


def paint(image, font_size, family):
    painter = QPainter(image)
    painter.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform)
    font = QFont(family)
    font.setPixelSize(round(font_size))
    painter.setFont(font)
    painter.setPen(QColor(INK))
    return painter


def nice_ticks(low, high, count=TICKS):
    """Valores redondos (1, 2 ou 5 vezes uma potência de 10) que cobrem de low a high."""
    if not high > low:
        low, high = (low - 0.5, high + 0.5) if low else (0.0, 1.0)
    raw = (high - low) / count
    power = 10.0 ** np.floor(np.log10(raw))
    step = next(n * power for n in (1, 2, 5, 10) if n * power >= raw * 0.999)
    return step * np.arange(np.floor(low / step + 1e-9), np.ceil(high / step - 1e-9) + 1)


def _tick_texts(ticks):
    """Todos com as mesmas casas decimais: as que o passo entre eles pede."""
    digits = int(max(0, -np.floor(np.log10(ticks[1] - ticks[0]) + 1e-9)))
    return [f"{t + 0:.{digits}f}".replace('.', decimal()) for t in np.round(ticks, digits)]


class Axes:
    """Área do gráfico, com o eixo Y e os títulos já desenhados. x e y convertem valores em px."""

    def __init__(self, painter, size, ticks, x_title, y_title, x_range):
        self.painter, metrics = painter, QFontMetricsF(painter.font())
        self.line = line = metrics.height()
        texts = _tick_texts(ticks)
        left = max(metrics.horizontalAdvance(t) for t in texts) + 0.5 * line
        self.area = area = QRectF(size.x() + left, size.y() + 2.6 * line, size.width() - left - 0.6 * line,
                                  size.height() - 5.4 * line)
        self.low, self.high, self.x_range = float(ticks[0]), float(ticks[-1]), x_range
        painter.drawText(QRectF(size.x(), size.y(), size.width(), 1.3 * line), Qt.AlignLeft | Qt.AlignTop, y_title)
        painter.drawText(QRectF(area.left(), area.bottom() + 1.5 * line, area.width(), 1.3 * line),
                         Qt.AlignHCenter | Qt.AlignTop, x_title)
        for tick, text in zip(ticks, texts):
            y = self.y(tick)
            painter.setPen(QPen(QColor(GRID), 0.05 * line))
            painter.drawLine(QPointF(area.left(), y), QPointF(area.right(), y))
            painter.setPen(QColor(MUTED))
            painter.drawText(QRectF(size.x(), y - line, left - 0.4 * line, 2 * line), Qt.AlignRight | Qt.AlignVCenter, text)

    def x(self, value):
        low, high = self.x_range
        return self.area.left() + self.area.width() * (value - low) / (high - low)

    def y(self, value):
        return self.area.bottom() - self.area.height() * (value - self.low) / (self.high - self.low)

    def bottom(self):
        self.painter.setPen(QPen(QColor(MUTED), 0.07 * self.line))
        self.painter.drawLine(self.area.bottomLeft(), self.area.bottomRight())

    def labels(self, places):
        """places: [(x em px, texto)] do eixo X. Os que encostariam no anterior ficam de fora."""
        self.painter.setPen(QColor(MUTED))
        metrics, last = QFontMetricsF(self.painter.font()), -1e9
        for x, text in places:
            width = metrics.horizontalAdvance(text)
            if x - width / 2 > last + 0.5 * self.line:
                self.painter.drawText(QRectF(x - width, self.area.bottom() + 0.2 * self.line, 2 * width, 1.2 * self.line),
                                      Qt.AlignHCenter | Qt.AlignTop, text)
                last = x + width / 2

    def number_labels(self, ticks):
        low, high = self.x_range
        inside = [(t, text) for t, text in zip(ticks, _tick_texts(ticks)) if low - 1e-9 <= t <= high * (1 + 1e-9)]
        self.labels([(self.x(t), text) for t, text in inside])


def _chart(width, font_size, family, draw):
    image = canvas(width, HEIGHT * width)
    painter = paint(image, font_size, family)
    try:
        draw(painter, QRectF(image.rect()))
    finally:
        painter.end()
    return image


def sizes_chart(diameters, unit, width, font_size, family):
    """Quantos objetos há em cada faixa de diâmetro. As faixas crescem em progressão geométrica."""
    counts, edges = size_classes(np.asarray(diameters))

    def draw(painter, size):
        ticks = nice_ticks(0, max(counts.max(), 1))
        ticks = ticks[np.isclose(ticks, np.round(ticks))]       # Não existe meio objeto
        axes = Axes(painter, size, ticks, tr("Diâmetro equivalente ({unit})", unit=unit), tr("Número de objetos"),
                    (0, len(counts)))
        for i, count in enumerate(counts):
            left, right, top = axes.x(i), axes.x(i + 1), axes.y(count)
            gap = 0.04 * axes.line
            painter.fillRect(QRectF(left + gap, top, right - left - 2 * gap, axes.area.bottom() - top), QColor(FILL))
            if count:
                painter.setPen(QColor(INK))
                painter.drawText(QRectF(left - 200, top - 1.2 * axes.line, right - left + 400, 1.2 * axes.line),
                                 Qt.AlignCenter, str(count))
        axes.bottom()
        axes.labels([(axes.x(i), significant(float(edge))) for i, edge in enumerate(edges)])

    return _chart(width, font_size, family, draw)


def layers_chart(fractions, thickness, unit, title, width, font_size, family):
    """Fração em área ao longo da profundidade. A largura de cada barra é a espessura da camada."""
    edges = np.concatenate([[0], np.cumsum(thickness)])

    def draw(painter, size):
        values = 100 * np.asarray(fractions)
        axes = Axes(painter, size, nice_ticks(0, max(float(values.max()), 1e-6)),
                    tr("Profundidade ({unit})", unit=unit), title, (0, float(edges[-1])))
        for low, high, value in zip(edges[:-1], edges[1:], values):
            left, right, top = axes.x(low), axes.x(high), axes.y(value)
            gap = 0.04 * axes.line if right - left > 0.4 * axes.line else 0
            painter.fillRect(QRectF(left + gap, top, right - left - 2 * gap, axes.area.bottom() - top), QColor(FILL))
        axes.bottom()
        axes.number_labels(nice_ticks(0, float(edges[-1])))

    return _chart(width, font_size, family, draw)


def points_chart(values, names, title, width, font_size, family):
    """Um valor por foto, na ordem delas. values: número ou None; onde falta um, a linha é interrompida."""
    known = [v for v in values if v is not None]

    def draw(painter, size):
        ticks = nice_ticks(min(known), max(known))
        axes = Axes(painter, size, ticks, tr("Foto"), title, (-0.5, len(values) - 0.5))
        axes.bottom()
        axes.labels([(axes.x(i), name) for i, name in enumerate(names)])
        points = [None if v is None else QPointF(axes.x(i), axes.y(v)) for i, v in enumerate(values)]
        painter.setPen(QPen(QColor(FILL), 0.07 * axes.line, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        for a, b in zip(points, points[1:]):
            if a and b:
                painter.drawLine(a, b)
        step = axes.area.width() / len(values)
        radius = min(0.22 * axes.line, 0.4 * step)
        painter.setPen(QPen(Qt.white, 0.07 * axes.line) if radius > 0.15 * axes.line else Qt.NoPen)
        painter.setBrush(QColor(FILL))
        for point in filter(None, points):
            painter.drawEllipse(point, radius, radius)

    return _chart(width, font_size, family, draw)


# Fotos

def scale_bar(size, unit):
    """Comprimento redondo de uma barra com cerca de um quinto de size."""
    power = 10.0 ** np.floor(np.log10(size / 5))
    length = max(n * power for n in (1, 2, 5, 10) if n * power <= size / 5 * 1.001)
    return length, f"{significant(length)} {unit}"


def photo(image, width, font_size, family, pixel=None, overlay=None):
    """
    A foto na largura pedida. pixel: (tamanho, unidade) para a barra de escala, ou None.
    overlay: (array RGBA, x, y) em px da foto, para marcar os objetos.
    """
    factor = width / image.width()
    result = canvas(width, max(1, factor * image.height()))
    painter = paint(result, font_size, family)
    try:
        painter.drawImage(QRectF(result.rect()), image)
        if overlay:
            colors, x, y = overlay
            colors = np.ascontiguousarray(colors)
            h, w = colors.shape[:2]
            painter.drawImage(QRectF(x * factor, y * factor, w * factor, h * factor),
                              QImage(colors.data, w, h, 4 * w, QImage.Format_RGBA8888))
        if pixel:
            length, text = scale_bar(image.width() * pixel[0], pixel[1])
            line = QFontMetricsF(painter.font()).height()
            bar = length / pixel[0] * factor
            inner = max(bar, QFontMetricsF(painter.font()).horizontalAdvance(text))
            box = QRectF(result.width() - inner - 1.4 * line, result.height() - 2.4 * line, inner + 0.9 * line, 1.9 * line)
            painter.fillRect(box, Qt.white)
            painter.drawText(QRectF(box.x(), box.y() + 0.1 * line, box.width(), 1.2 * line), Qt.AlignCenter, text)
            painter.fillRect(QRectF(box.center().x() - bar / 2, box.bottom() - 0.5 * line, bar, 0.2 * line), QColor(INK))
    finally:
        painter.end()
    return result
