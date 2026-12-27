"""Foto da camada, com zoom, medição, barra de escala e recorte feitos sobre ela."""
from collections import OrderedDict

from PySide6.QtCore import QLineF, QPoint, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QFrame, QGraphicsPixmapItem, QGraphicsScene, QGraphicsView

import photos
import theme
from qt_images import photo_pixmap

SELECT, MEASURE, SCALE, CROP = 'select', 'measure', 'scale', 'crop'
CLICK_DISTANCE = 4      # Movimento, em px de tela, até o qual o gesto é um clique
MIN_CROP = 5            # Menor lado do recorte, em px da foto
LEVEL = 0.03            # Inclinação até a qual a barra de escala é considerada horizontal
WHEEL_STEP = 120        # Quanto o Qt conta por passo da roda
MAX_ZOOM = 40           # px de tela por px da foto


class Overlay(QGraphicsPixmapItem):
    """Outra foto por cima, transparente ou mostrando só a diferença entre as duas."""
    difference = False

    def paint(self, painter, option, widget=None):
        if self.difference:
            painter.setCompositionMode(QPainter.CompositionMode_Difference)
        super().paint(painter, option, widget)


class PhotoView(QGraphicsView):
    """As posições nos sinais estão em px da foto atual, a partir do canto superior esquerdo."""
    cursor_moved = Signal(object)               # QPointF, ou None fora da foto
    line_drawn = Signal(QPointF, QPointF)       # Medida nova
    bar_changed = Signal()                      # Pontas da barra de escala
    crop_changed = Signal()
    photo_stepped = Signal(int)                 # -1: foto anterior; 1: seguinte
    menu_requested = Signal(QPoint)             # Clique direito sobre a foto, em px do monitor

    def __init__(self, parent=None):
        self.photo = QGraphicsPixmapItem()
        self.photo.setTransformationMode(Qt.SmoothTransformation)
        scene = QGraphicsScene()
        scene.addItem(self.photo)
        self.overlay = Overlay(self.photo)
        self.overlay.setTransformationMode(Qt.SmoothTransformation)
        self.overlay.hide()
        super().__init__(scene, parent)
        scene.setParent(self)   # A view não é dona da cena: sem isto, o Python pode apagá-la antes
        self.setObjectName('viewer')
        self.setFrameShape(QFrame.NoFrame)
        self.setMouseTracking(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        # Os desenhos ficam em posições de tela: atualizar só a parte da foto os deixaria cortados
        self.setViewportUpdateMode(QGraphicsView.FullViewportUpdate)
        self.setTransformationAnchor(QGraphicsView.NoAnchor)

        self._recent = OrderedDict()    # Últimas fotos lidas: a anterior já esteve na tela
        self.tool = SELECT
        self.lines = []         # [(ponto, ponto, texto)] já medidas
        self.named_lines = []   # O mesmo, com o texto na ponta: as duas diagonais se cruzam no meio
        self.format_line = lambda a, b: ''
        self.bar = []           # Até duas pontas da barra de escala
        self.crop = None        # QRectF
        self.wheel_steps = False    # A roda troca de foto, e Ctrl + roda dá o zoom
        self._wheel = 0             # Quanto a roda girou desde a última troca
        self.fitted = True      # A foto acompanha o tamanho da janela até o primeiro zoom
        self._draft = None      # Medida sendo desenhada
        self._second = False    # O primeiro clique já marcou uma ponta: o próximo marca a outra
        self._press = None      # Posição de tela do último clique
        self._pan = None
        self._bar_grab = None   # (pontas que o arraste move, onde elas estavam, onde o mouse estava)
        self._edges = None      # Lados do recorte que o arraste move
        self._drag_start = None

    # Foto e zoom

    def set_photo(self, path):
        """Mostra outra foto. Mantém o zoom e a posição se ela tem o mesmo tamanho."""
        self.set_pixmap(self._read(path))

    def set_pixmap(self, pixmap):
        same_size = pixmap.size() == self.photo.pixmap().size()
        self.photo.setPixmap(pixmap)
        self._image = None
        self._draft = None
        if not same_size:
            self.crop = None
            self.fit()
        self.viewport().update()

    def _read(self, path):
        if not path:
            return QPixmap()
        key = str(path), *(photos.stamp(path) or ())        # Um tratamento troca a foto
        if key not in self._recent:
            self._recent[key] = photo_pixmap(path)
        self._recent.move_to_end(key)
        while len(self._recent) > 3:
            self._recent.popitem(last=False)
        return self._recent[key]

    def set_overlay(self, path, opacity=0.5, difference=False):
        """Mostra outra foto sobre a atual. path None tira."""
        self.overlay.setPixmap(self._read(path))
        self.overlay.setOpacity(1 if difference else opacity)
        self.overlay.difference = difference
        self.overlay.setVisible(path is not None)
        self.viewport().update()

    def area(self):
        return QRectF(self.photo.pixmap().rect())

    def gray_at(self, point):
        """Tom de cinza (0 a 255) mostrado naquele px."""
        if self._image is None:
            self._image = self.photo.pixmap().toImage()
        return QColor(self._image.pixel(int(point.x()), int(point.y()))).lightness()

    def fit(self):
        self.fitted = True
        area = self.area()
        if not area.isEmpty():
            self._set_zoom(self._fit_zoom())
            self.centerOn(area.center())

    def _fit_zoom(self):
        area, view = self.area(), self.viewport().size()
        return min(view.width() / area.width(), view.height() / area.height())

    def zoom(self):
        return self.transform().m11()

    def _set_zoom(self, zoom):
        # Margem em volta: permite aproximar os cantos da foto do centro da tela
        margin_x, margin_y = self.viewport().width() / zoom, self.viewport().height() / zoom
        self.setSceneRect(self.area().adjusted(-margin_x, -margin_y, margin_x, margin_y))
        self.resetTransform()
        self.scale(zoom, zoom)

    def zoom_by(self, factor, anchor=None):
        """Aproxima mantendo parado o ponto de tela anchor (o centro, se não for dado)."""
        if self.area().isEmpty():
            return
        anchor = anchor or self.viewport().rect().center()
        target = self.mapToScene(anchor)
        fit = self._fit_zoom()
        self._set_zoom(min(max(self.zoom() * factor, fit / 2), max(MAX_ZOOM, fit)))
        self.fitted = False
        moved = QPointF(self.mapFromScene(target) - anchor)
        self._scroll(moved)

    def zoom_actual(self):
        self.zoom_by(1 / self.zoom() / self.devicePixelRatioF())

    def _scroll(self, delta):
        for bar, step in ((self.horizontalScrollBar(), delta.x()), (self.verticalScrollBar(), delta.y())):
            bar.setValue(bar.value() + round(step))

    def wheelEvent(self, event):
        event.accept()
        turn = event.angleDelta().y()
        if not self.wheel_steps or event.modifiers() & Qt.ControlModifier:
            if turn:
                self.zoom_by(1.2 if turn > 0 else 1 / 1.2, event.position().toPoint())
        elif event.buttons() == Qt.NoButton and not self._draft:    # Não perde uma medida pela metade
            # Um touchpad manda muitos passos pequenos: só troca a cada passo inteiro de roda
            self._wheel = turn if turn * self._wheel < 0 else self._wheel + turn
            steps = int(self._wheel / WHEEL_STEP)
            if steps:
                self._wheel -= steps * WHEEL_STEP
                self.photo_stepped.emit(-steps)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.fitted:
            self.fit()

    # Ferramentas

    def set_tool(self, tool):
        self.tool = tool
        self._draft = self._edges = self._bar_grab = None
        self.crop = None
        self.bar = []
        self.viewport().setCursor(Qt.OpenHandCursor if tool == SELECT else Qt.CrossCursor)
        self.viewport().update()

    def set_lines(self, lines, named=()):
        self.lines, self.named_lines = lines, list(named)
        self.viewport().update()

    def set_bar(self, points):
        self.bar = points
        self.viewport().update()
        self.bar_changed.emit()

    def set_crop(self, rect):
        self.crop = rect
        self.viewport().update()
        self.crop_changed.emit()

    def focus_bar(self):
        """Mostra a barra de escala de perto, ou a foto inteira se não há barra."""
        self.fit()
        if len(self.bar) == 2:
            bar = QRectF(*self.bar).normalized()
            self.fitted = False
            self._set_zoom(min(max(self.viewport().width() / max(2 * bar.width(), 1), self._fit_zoom()), MAX_ZOOM))
            self.centerOn(bar.center())

    def _grab_bar(self, pos):
        """Pontas da barra que o mouse pega ali: uma, as duas (no meio da linha) ou nenhuma."""
        pos, reach = QPointF(pos), theme.px(9)
        ends = [QPointF(self.mapFromScene(p)) for p in self.bar]
        # A alça fica abaixo da ponta, para não cobrir a borda da barra que se quer ver
        distances = [min(QLineF(pos, end).length(), QLineF(pos, end + self._handle_offset()).length()) for end in ends]
        if distances and min(distances) <= reach:
            return (distances.index(min(distances)),)
        if len(ends) == 2:
            line, delta = ends[1] - ends[0], pos - ends[0]
            along = QPointF.dotProduct(line, delta) / max(QPointF.dotProduct(line, line), 1)
            if 0 < along < 1 and QLineF(pos, ends[0] + line * along).length() <= reach:
                return (0, 1)
        return ()

    def _handle_offset(self):
        return QPointF(0, theme.px(18))

    def _drag_bar(self, pos):
        ends, before, start = self._bar_grab
        delta, area, bar = self.mapToScene(pos) - start, self.area(), list(before)
        # A barra inteira para na borda da foto sem mudar de comprimento
        xs, ys = [before[i].x() for i in ends], [before[i].y() for i in ends]
        delta = QPointF(min(max(delta.x(), -min(xs)), area.width() - max(xs)),
                        min(max(delta.y(), -min(ys)), area.height() - max(ys)))
        for i in ends:
            bar[i] = before[i] + delta
        if len(ends) == 1 and len(bar) == 2:
            moved, other = bar[ends[0]], bar[1 - ends[0]]
            if abs(moved.y() - other.y()) <= LEVEL * abs(moved.x() - other.x()):
                moved.setY(other.y())
        self.set_bar(bar)

    def crop_box(self):
        """(x, y, largura, altura) em px inteiros, ou None."""
        if self.crop is None:
            return None
        rect = self.crop.normalized().intersected(self.area())
        x0, y0, x1, y1 = (round(v) for v in (rect.left(), rect.top(), rect.right(), rect.bottom()))
        return (x0, y0, x1 - x0, y1 - y0) if min(x1 - x0, y1 - y0) >= MIN_CROP else None

    def _inside(self, pos):
        """Posição na foto, trazida para a borda se o mouse saiu dela."""
        point, area = self.mapToScene(pos), self.area()
        return QPointF(min(max(point.x(), 0), area.width()), min(max(point.y(), 0), area.height()))

    def _grab(self, pos):
        """Lados do recorte perto do mouse; os quatro, se ele está dentro."""
        if self.crop is None:
            return None
        rect = QRectF(self.mapFromScene(self.crop.topLeft()), self.mapFromScene(self.crop.bottomRight()))
        reach = theme.px(8)
        if not rect.adjusted(-reach, -reach, reach, reach).contains(QPointF(pos)):
            return None
        near = {name for name, distance in (
            ('left', pos.x() - rect.left()), ('right', pos.x() - rect.right()),
            ('top', pos.y() - rect.top()), ('bottom', pos.y() - rect.bottom())) if abs(distance) <= reach}
        return near or {'left', 'right', 'top', 'bottom'}

    def mousePressEvent(self, event):
        if self.area().isEmpty():
            return
        self._press = event.position().toPoint()
        ends = self._grab_bar(self._press) if self.tool == SCALE and event.button() == Qt.LeftButton else ()
        # O botão do meio e o direito movem a foto com qualquer ferramenta
        if ends:
            self._bar_grab = ends, [QPointF(p) for p in self.bar], self.mapToScene(self._press)
        elif event.button() != Qt.LeftButton or self.tool in (SELECT, SCALE):
            self._pan = event.position().toPoint()
            if self.tool == SELECT:
                self.viewport().setCursor(Qt.ClosedHandCursor)
        elif self.tool == MEASURE:
            point = self._inside(event.position().toPoint())
            self._second = self._draft is not None
            self._draft = [self._draft[0] if self._second else point, point]
        elif self.tool == CROP:
            self._drag_start = self._inside(event.position().toPoint())
            self._edges = self._grab(event.position().toPoint())
            if self._edges is None:     # Fora do recorte: começa outro
                self.set_crop(QRectF(self._drag_start, self._drag_start))
                self._edges = {'right', 'bottom'}

    def mouseMoveEvent(self, event):
        scene = self.mapToScene(event.position().toPoint())
        area = self.area()
        inside = 0 <= scene.x() < area.width() and 0 <= scene.y() < area.height()
        self.cursor_moved.emit(scene if inside else None)
        if self._pan is not None:
            self._scroll(QPointF(self._pan - event.position().toPoint()))
            self._pan = event.position().toPoint()
            self.fitted = False
        elif self._draft:
            self._draft[1] = self._inside(event.position().toPoint())
            self.viewport().update()
        elif self._bar_grab:
            self._drag_bar(event.position().toPoint())
        elif self.tool == SCALE:
            ends = self._grab_bar(event.position().toPoint())
            self.viewport().setCursor((Qt.CrossCursor, Qt.SizeHorCursor, Qt.SizeAllCursor)[len(ends)])
        elif self._edges:
            self._drag_crop(self._inside(event.position().toPoint()))
        elif self.tool == CROP:
            edges = self._grab(event.position().toPoint()) or set()
            self.viewport().setCursor({
                4: Qt.SizeAllCursor,
                2: Qt.SizeFDiagCursor if edges in ({'left', 'top'}, {'right', 'bottom'}) else Qt.SizeBDiagCursor,
                1: Qt.SizeHorCursor if edges & {'left', 'right'} else Qt.SizeVerCursor,
            }.get(len(edges), Qt.CrossCursor))

    def _drag_crop(self, point):
        rect = QRectF(self.crop)
        if len(self._edges) == 4:
            delta, area = point - self._drag_start, self.area()
            rect.translate(min(max(delta.x(), -rect.left()), area.width() - rect.right()),
                           min(max(delta.y(), -rect.top()), area.height() - rect.bottom()))
            self._drag_start = point
        for edge, value in (('left', point.x()), ('right', point.x()), ('top', point.y()), ('bottom', point.y())):
            if len(self._edges) < 4 and edge in self._edges:
                getattr(rect, 'set' + edge.capitalize())(value)
        self.set_crop(rect)

    def mouseReleaseEvent(self, event):
        moved = (event.position().toPoint() - self._press).manhattanLength() if self._press is not None else 0
        clicked = self._press is not None and moved < CLICK_DISTANCE
        if self._bar_grab:
            pass    # Já está no lugar; um clique sobre a barra não recomeça a marcação
        elif self.tool == SCALE and event.button() == Qt.LeftButton and clicked:
            self.set_bar((self.bar if len(self.bar) < 2 else []) + [self._inside(event.position().toPoint())])
        elif self._draft and event.button() == Qt.LeftButton and (self._second or not clicked):
            # Sem arraste, a primeira ponta fica presa ao mouse até o segundo clique
            line, self._draft = self._draft, None
            if line[0] != line[1]:
                self.line_drawn.emit(*line)
        elif self._edges:
            # Lados cruzados pelo arraste voltam à ordem normal; um clique sem arraste apaga
            self.set_crop(self.crop.normalized() if self.crop_box() else None)
        self._press = self._pan = self._edges = self._bar_grab = None
        if self.tool == SELECT:
            self.viewport().setCursor(Qt.OpenHandCursor)
        self.viewport().update()
        if clicked and event.button() == Qt.RightButton:
            self.menu_requested.emit(event.globalPosition().toPoint())

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape and self._draft:
            self._draft = None
            self.viewport().update()
        else:
            super().keyPressEvent(event)

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.cursor_moved.emit(None)

    # Desenhos sobre a foto, sempre com a mesma espessura na tela

    def drawForeground(self, painter, _):
        if self.area().isEmpty():
            return
        painter.save()
        painter.resetTransform()
        painter.setRenderHint(QPainter.Antialiasing)
        if self.crop is not None:
            self._draw_crop(painter)
        for a, b, text in self.lines:
            self._draw_line(painter, a, b, text)
        for a, b, text in self.named_lines:
            self._draw_line(painter, a, b, text, at_end=True)
        if self._draft:
            self._draw_line(painter, *self._draft, self.format_line(*self._draft))
        self._draw_bar(painter)
        painter.restore()

    def _strokes(self):
        for color, width in ((theme.MARK_OUTLINE, 5), (theme.MARK, 2)):
            pen = QPen(QColor(color), theme.px(width))
            pen.setCapStyle(Qt.RoundCap)
            yield pen

    def _draw_line(self, painter, a, b, text, at_end=False):
        a, b = QPointF(self.mapFromScene(a)), QPointF(self.mapFromScene(b))
        for pen in self._strokes():
            painter.setPen(pen)
            painter.drawLine(a, b)
        font = QFont(self.font())
        font.setPixelSize(theme.px(14))
        font.setBold(True)
        font.setLetterSpacing(QFont.AbsoluteSpacing, theme.px(1))    # O contorno não encosta na letra vizinha
        anchor = b if at_end else (a + b) / 2
        path = QPainterPath()
        path.addText(anchor + QPointF(theme.px(9), -theme.px(9)), font, text)
        painter.strokePath(path, QPen(QColor(theme.MARK_OUTLINE), theme.px(4), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.fillPath(path, QColor(theme.MARK))

    def _draw_bar(self, painter):
        ends = [QPointF(self.mapFromScene(p)) for p in self.bar]
        tick = QPointF(0, theme.px(10))
        for pen in self._strokes():
            painter.setPen(pen)
            for end in ends:
                painter.drawLine(end - tick, end + self._handle_offset())
            if len(ends) == 2:
                painter.drawLine(*ends)
        painter.setPen(QPen(QColor(theme.MARK_OUTLINE), theme.px(2)))
        painter.setBrush(QColor(theme.MARK))
        for end in ends:
            painter.drawEllipse(end + self._handle_offset(), theme.px(6), theme.px(6))
        painter.setBrush(Qt.NoBrush)

    def _draw_crop(self, painter):
        corners = self.crop.normalized()
        rect = QRectF(self.mapFromScene(corners.topLeft()), self.mapFromScene(corners.bottomRight()))
        photo = self.area()
        outside = QPainterPath()
        outside.addRect(QRectF(self.mapFromScene(photo.topLeft()), self.mapFromScene(photo.bottomRight())))
        outside.addRect(rect)       # Preenchimento par-ímpar: o miolo fica transparente
        painter.fillPath(outside, QColor(16, 22, 20, 150))
        for pen in self._strokes():
            painter.setPen(pen)
            painter.drawRect(rect)
