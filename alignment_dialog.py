"""Conferência do alinhamento calculado e ajuste manual de uma foto sobre outra."""
from dataclasses import replace
from pathlib import Path

import numpy as np
from PySide6.QtCore import QPointF, QRectF, QSignalBlocker, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QImage, QPainter, QPen, QPixmap, QTransform
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFrame,
                               QGraphicsPixmapItem, QGraphicsScene, QGraphicsView, QGridLayout, QHBoxLayout,
                               QHeaderView, QLabel, QPushButton, QSlider, QTableWidget, QTableWidgetItem, QVBoxLayout)

import background
import theme
from alignment import (_apply, _compose, _invert, common_area, fit_from, fit_points, matrix_of, movement_of, overlay,
                       read_gray8, without_zoom)
from formatting import number
from i18n import mark, tr

STAY = np.eye(2, 3)
MANUAL = mark("Ajustada à mão")


class ZoomGraphicsView(QGraphicsView):
    def __init__(self, scene, parent=None):
        super().__init__(scene, parent)
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.AnchorUnderMouse)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setFrameShape(QFrame.NoFrame)

    def wheelEvent(self, event):
        factor = 1.15 if event.angleDelta().y() > 0 else 1 / 1.15
        self.scale(factor, factor)
        event.accept()


class AlignmentDialog(QDialog):
    """ Mostra o alinhamento calculado para conferência, antes de gravar. """
    FEW_BLOCKS = 30 # Abaixo disso, poucas regiões coincidem e o encaixe pode estar errado

    def __init__(self, alignment, parent=None, zoom=True):
        super().__init__(parent)
        self.setWindowTitle(tr("Conferir Alinhamento"))
        self.resize(1000, 800)
        self.automatic = {True: alignment}      # O calculado, com e sem correção de ampliação
        self.manual = {}        # {posição: matriz} do que foi ajustado à mão ou movido junto
        self.adjusted = set()   # Só as ajustadas à mão

        layout = QVBoxLayout(self)

        # 1. Sobreposição de cada foto com a anterior
        self.scene = QGraphicsScene()
        self.pixmap_item = QGraphicsPixmapItem()
        self.scene.addItem(self.pixmap_item)
        self.view = ZoomGraphicsView(self.scene)
        layout.addWidget(self.view, stretch=3)

        preview_layout = QHBoxLayout()
        self.previewLabel = QLabel()
        preview_layout.addWidget(self.previewLabel)
        self.previewSlider = QSlider(Qt.Horizontal)
        self.previewSlider.setRange(1, len(alignment.files) - 1)
        self.previewSlider.setPageStep(1)
        self.previewSlider.valueChanged.connect(self.update_preview)
        preview_layout.addWidget(self.previewSlider, stretch=1)
        self.beforeCheck = QCheckBox(tr("Mostrar antes"))
        self.beforeCheck.toggled.connect(self.update_preview)
        preview_layout.addWidget(self.beforeCheck)
        self.adjustButton = QPushButton(tr("Ajustar à mão…"), clicked=self.adjust, autoDefault=False)
        self.adjustButton.setToolTip(tr("Move, gira ou encaixa por pontos a foto em ciano."))
        preview_layout.addWidget(self.adjustButton)
        layout.addLayout(preview_layout)
        layout.addWidget(QLabel(tr("<i>Cinza: as duas fotos coincidem. Vermelho ou ciano: há diferença. Use a roda do mouse para o zoom.</i>")))

        # 2. Tabela
        headers = [tr("Imagem"), "X (px)", "Y (px)", tr("Rotação"), tr("Ampliação"), tr("Regiões iguais"), tr("Erro (px)"), tr("Situação")]
        self.table = QTableWidget(len(alignment.files), len(headers))
        self.table.setHorizontalHeaderLabels(headers)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.currentCellChanged.connect(lambda row, *_: self.previewSlider.setValue(max(row, 1)))
        layout.addWidget(self.table, stretch=2)

        # 3. Ampliação
        self.zoomCheck = QCheckBox(tr("Corrigir diferenças de ampliação"))
        self.zoomCheck.setToolTip(tr(
            "Ligado: as fotos ficam todas com a ampliação da referência. É o certo quando o microscópio mudou de\n"
            "ampliação ou de foco, porque a mesma escala passa a valer para todas.\n"
            "Desligado: as fotos só são movidas e giradas, e nenhum poro muda de tamanho."))
        self.zoomCheck.setChecked(zoom)
        self.zoomCheck.toggled.connect(self.update_result)
        layout.addWidget(self.zoomCheck)
        self.zoomNote = QLabel(wordWrap=True)
        layout.addWidget(self.zoomNote)

        # 4. Avisos e botões
        self.warning = QLabel(wordWrap=True)
        layout.addWidget(self.warning)

        buttons = QHBoxLayout()
        self.cropCheck = QCheckBox(tr("Recortar a área comum"))
        self.cropCheck.setToolTip(tr("Sem o recorte, as bordas vazias ficam pretas e contam como área escura na porcentagem do modo voxel."))
        self.cropCheck.setChecked(True)
        buttons.addWidget(self.cropCheck)
        buttons.addStretch()
        btn_cancel = QPushButton(tr("Cancelar"), clicked=self.reject, autoDefault=False)
        self.applyButton = QPushButton(tr("Aplicar"), clicked=self.accept)
        self.applyButton.setDefault(True)
        buttons.addWidget(btn_cancel)
        buttons.addWidget(self.applyButton)
        layout.addLayout(buttons)

        self.update_result()

    # Resultado

    def update_result(self):
        """Junta o calculado com o que foi ajustado à mão."""
        zoom = self.zoomCheck.isChecked()
        if zoom not in self.automatic:
            self.automatic[zoom] = without_zoom(self.automatic[True])
        automatic = self.automatic[zoom]
        matrices = list(automatic.matrices)
        for i, matrix in self.manual.items():
            matrices[i] = matrix if zoom else matrix_of((*movement_of(matrix, automatic.size)[:3], 1), automatic.size)
        self.alignment = replace(automatic, matrices=matrices)
        self.crop = common_area(self.alignment)
        self.fill_table()
        self.update_notes()
        self.update_preview()

    def fill_table(self):
        alignment = self.alignment
        different = alignment.different_zooms()
        for i, file in enumerate(alignment.files):
            status, zoom = self.status(i), alignment.zooms[i]
            if alignment.matrices[i] is None:
                values = [file.name, "-", "-", "-", "-", "-", "-", tr(status)]
            else:
                dx, dy, angle, factor = alignment.movement(i)
                size = f"{number(factor * 100, 2)}%"
                if not self.zoomCheck.isChecked() and zoom is not None and i != alignment.reference:
                    size = tr("{zoom}%, não corrigida", zoom=number(zoom * 100, 2))
                measured = i not in self.manual
                values = [file.name, number(dx, 1), number(dy, 1), f"{number(angle, 2)}°", size,
                          str(alignment.blocks[i]) if measured else "-",
                          number(alignment.errors[i], 1) if measured else "-", tr(status)]
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setTextAlignment(Qt.AlignCenter)
                if status in ("Conferir", "Não encaixou") or column == 4 and i in different:
                    item.setBackground(QBrush(QColor("#fdebd0")))
                    item.setForeground(QBrush(QColor("black")))
                self.table.setItem(i, column, item)

    def update_notes(self):
        alignment = self.alignment
        different = alignment.different_zooms()
        self.zoomNote.setText(self.zoom_note(different))
        self.zoomNote.setVisible(bool(different))

        notes = []
        if alignment.failed:
            notes.append(tr("<b>Não encaixaram e ficarão como estão:</b> {names}", names=", ".join(alignment.failed)))
        doubtful = [f.name for i, f in enumerate(alignment.files) if self.status(i) == "Conferir"]
        if doubtful:
            notes.append(tr("<b>Confira na prévia, pois há poucas regiões em comum:</b> {names}",
                            names=", ".join(doubtful)))
        self.warning.setText("<br>".join(notes))
        self.warning.setVisible(bool(notes))

        self.cropCheck.setEnabled(bool(self.crop))
        self.cropCheck.setText(tr("Recortar a área comum ({width} x {height} px)", width=self.crop[2],
                                  height=self.crop[3]) if self.crop else tr("Recortar a área comum"))
        self.applyButton.setEnabled(len(alignment.failed) < len(alignment.files) - 1)

    def zoom_note(self, different):
        if not different:
            return ""
        alignment = self.alignment
        known = [i for i, zoom in enumerate(alignment.zooms) if zoom is not None and i != alignment.reference]
        reference = alignment.files[alignment.reference].name
        worst = max(different, key=lambda i: abs(alignment.zooms[i] - 1))
        zoom, name = alignment.zooms[worst], alignment.files[worst].name
        if len(different) > len(known) / 2 and len(known) > 1:
            text = tr("<b>A referência, {name}, tem ampliação diferente da maioria das fotos.</b> "
                      "Confira se a escala foi tirada dela.", name=reference)
        else:
            text = tr("<b>Ampliação diferente da referência, {name}:</b> {names}.", name=reference, names=", ".join(
                f"{alignment.files[i].name} ({number(alignment.zooms[i] * 100, 2)}%)" for i in different))
        if self.zoomCheck.isChecked():
            area = (zoom ** 2 - 1) * 100
            return text + " " + tr(
                "Com a correção, 100 px em {name} passam a medir {length} px, e as áreas mudam {area}%.", name=name,
                length=number(zoom * 100, 1), area=("+" if area > 0 else "") + number(area, 1))
        return text + " " + tr(
            "Sem a correção, {name} mantém o tamanho e sobra um desencontro de até {error} px na borda dela.",
            name=name, error=number(alignment.leftover(worst), 0))

    def status(self, i):
        """Situação da foto i, em português em qualquer idioma: é gravada no projeto. Mostre com tr()."""
        if i in self.adjusted:
            return MANUAL
        if self.alignment.matrices[i] is None:
            return mark("Não encaixou")
        if i == self.alignment.reference:
            return mark("Referência")
        return mark("Conferir") if self.alignment.blocks[i] < self.FEW_BLOCKS else mark("OK")

    def selected_crop(self):
        return self.crop if self.crop and self.cropCheck.isChecked() else None

    def adjust(self):
        """Ajuste à mão da foto que está em ciano na prévia."""
        i, alignment = self.previewSlider.value(), self.alignment
        dialog = ManualAlignmentDialog(alignment.files, alignment.matrices, i, self.zoomCheck.isChecked(),
                                       alignment.size, self)
        if dialog.exec() != QDialog.Accepted:
            return
        for k, matrix in dialog.result_matrices().items():
            self.manual[k] = matrix
        self.adjusted.add(i)
        if dialog.zoomCheck.isChecked() != self.zoomCheck.isChecked():
            self.zoomCheck.setChecked(dialog.zoomCheck.isChecked())     # Também refaz a tela
        else:
            self.update_result()

    def update_preview(self):
        i = self.previewSlider.value()
        files, matrices = self.alignment.files, self.alignment.matrices
        pair = (None, None) if self.beforeCheck.isChecked() else (matrices[i - 1], matrices[i])
        image = overlay(files[i - 1], files[i], *pair)
        height, width = image.shape[:2]
        self.pixmap_item.setPixmap(QPixmap.fromImage(
            QImage(image.tobytes(), width, height, 3 * width, QImage.Format_RGB888)))
        self.scene.setSceneRect(QRectF(0, 0, width, height))
        self.previewLabel.setText(tr("{before} (vermelho) e {now} (ciano)", before=files[i - 1].name,
                                     now=files[i].name))

    def showEvent(self, event):
        super().showEvent(event)
        self.view.fitInView(self.scene.sceneRect(), Qt.KeepAspectRatio)


# Ajuste manual

MOVE, POINTS = 'move', 'points'


class Layer(QGraphicsPixmapItem):
    """Uma foto em uma cor só. As cores das duas se somam: onde elas coincidem, o resultado é cinza."""

    def __init__(self):
        super().__init__()
        self.setTransformationMode(Qt.SmoothTransformation)

    def paint(self, painter, option, widget=None):
        painter.setCompositionMode(QPainter.CompositionMode_Plus)
        super().paint(painter, option, widget)

    def set_photo(self, path, color):
        gray = read_gray8(path)
        low, high = np.percentile(gray[gray > 0], (5, 95)) if gray.any() else (0, 1)
        # Mesma faixa de brilho nas duas: a cor deve indicar só diferença de posição
        gray = np.clip((gray.astype(np.float32) - low) * (200 / max(high - low, 1)) + 20, 0, 255).astype(np.uint8)
        image = np.zeros((*gray.shape, 3), np.uint8)
        image[..., color] = gray[..., None]
        height, width = gray.shape
        self.setPixmap(QPixmap.fromImage(QImage(image.tobytes(), width, height, 3 * width, QImage.Format_RGB888)))

    def set_matrix(self, matrix):
        # As matrizes contam a partir do centro do primeiro px; a tela, do canto dele
        (a, c, x), (b, d, y) = _compose(_compose(np.array([[1, 0, .5], [0, 1, .5]]), matrix),
                                        np.array([[1, 0, -.5], [0, 1, -.5]]))
        self.setTransform(QTransform(a, b, c, d, x, y))


class ManualView(ZoomGraphicsView):
    dragged = Signal(QPointF)       # Quanto a foto andou, em px
    clicked = Signal(QPointF)
    nudged = Signal(int, int)

    def __init__(self, scene, parent=None):
        super().__init__(scene, parent)
        self.setDragMode(QGraphicsView.NoDrag)
        self.setBackgroundBrush(QColor(0, 0, 0))
        self.setFocusPolicy(Qt.StrongFocus)
        self.setViewportUpdateMode(QGraphicsView.FullViewportUpdate)
        self.tool, self.last, self.panning = MOVE, None, False
        self.marks = []         # [(ponto, número, cor)] em px da cena

    def set_tool(self, tool):
        self.tool = tool
        self.viewport().setCursor(Qt.SizeAllCursor if tool == MOVE else Qt.CrossCursor)

    def mousePressEvent(self, event):
        position = event.position().toPoint()
        if event.button() == Qt.LeftButton and self.tool == POINTS:
            self.clicked.emit(self.mapToScene(position))
        elif event.button() in (Qt.LeftButton, Qt.MiddleButton, Qt.RightButton):
            self.last, self.panning = position, event.button() != Qt.LeftButton

    def mouseMoveEvent(self, event):
        if self.last is None:
            return
        position = event.position().toPoint()
        if self.panning:
            step = self.last - position
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() + step.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() + step.y())
        else:
            self.dragged.emit(self.mapToScene(position) - self.mapToScene(self.last))
        self.last = position

    def mouseReleaseEvent(self, event):
        self.last = None

    def keyPressEvent(self, event):
        steps = {Qt.Key_Left: (-1, 0), Qt.Key_Right: (1, 0), Qt.Key_Up: (0, -1), Qt.Key_Down: (0, 1)}
        if event.key() in steps:
            size = 10 if event.modifiers() & Qt.ShiftModifier else 1
            self.nudged.emit(*(size * v for v in steps[event.key()]))
        else:
            super().keyPressEvent(event)

    def drawForeground(self, painter, _):
        painter.save()
        painter.resetTransform()
        painter.setRenderHint(QPainter.Antialiasing)
        for point, text, color in self.marks:
            at = QPointF(self.mapFromScene(point))
            for pen in (QPen(QColor("black"), theme.px(4)), QPen(QColor(color), theme.px(2))):
                painter.setPen(pen)
                painter.drawEllipse(at, theme.px(7), theme.px(7))
            painter.drawText(at + QPointF(theme.px(11), -theme.px(8)), text)
        painter.restore()


class ManualAlignmentDialog(QDialog):
    """
    Encaixa uma foto sobre outra: arrastando, pelos números, por pontos iguais marcados nas duas ou
    deixando o programa terminar a partir de uma posição próxima.
    """

    def __init__(self, files, matrices, index, zoom, size, parent=None, choose_crop=False):
        """
        files e matrices: todas as fotos e a posição atual de cada uma (None: não encaixou).
        index: a foto a ajustar. choose_crop: pergunta se deve recortar a área comum.
        """
        super().__init__(parent)
        self.files, self.index, self.size = files, index, size
        self.matrices = [STAY if m is None else m for m in matrices]
        self.matrix = self.start = self.matrices[index]
        self.pairs = []         # [(ponto na foto parada, ponto nesta)], em px de cada uma
        self.pending = None     # O primeiro ponto do par, ainda sem o segundo
        self.setWindowTitle(tr("Ajustar o alinhamento de {name}", name=Path(files[index]).stem))
        self.resize(theme.px(1000), theme.px(780))
        layout = QVBoxLayout(self)

        top = QHBoxLayout()
        top.addWidget(QLabel(tr("Comparar com")))
        self.otherCombo = QComboBox()
        for i, file in enumerate(files):
            if i != index:
                self.otherCombo.addItem(file.name, i)
        self.otherCombo.setCurrentIndex(self.otherCombo.findData(index - 1 if index else 1))
        self.otherCombo.currentIndexChanged.connect(self.change_other)
        top.addWidget(self.otherCombo)
        top.addStretch()
        self.tools = QButtonGroup(self)
        self.moveButton = QPushButton(tr("Arrastar a foto"), checkable=True, checked=True, autoDefault=False)
        self.pointsButton = QPushButton(tr("Marcar pontos iguais"), checkable=True, autoDefault=False)
        for button, tool in ((self.moveButton, MOVE), (self.pointsButton, POINTS)):
            self.tools.addButton(button)
            button.clicked.connect(lambda _=False, t=tool: self.set_tool(t))
            top.addWidget(button)
        self.clearButton = QPushButton(tr("Apagar os pontos"), clicked=self.clear_points, autoDefault=False)
        top.addWidget(self.clearButton)
        layout.addLayout(top)

        self.scene = QGraphicsScene(self)
        self.fixed, self.moving = Layer(), Layer()
        self.scene.addItem(self.fixed)
        self.scene.addItem(self.moving)
        self.view = ManualView(self.scene)
        self.view.dragged.connect(lambda step: self.shift(step.x(), step.y()))
        self.view.nudged.connect(self.shift)
        self.view.clicked.connect(self.mark_point)
        layout.addWidget(self.view, stretch=1)
        self.helpLabel = QLabel(wordWrap=True)
        layout.addWidget(self.helpLabel)

        form = QGridLayout()
        form.setHorizontalSpacing(theme.px(10))
        self.fields = []
        for column, (text, limit, decimals, step, suffix) in enumerate((
                ("X", 100000, 1, 1, " px"), ("Y", 100000, 1, 1, " px"), (tr("Rotação"), 180, 2, .05, "°"),
                (tr("Ampliação"), 1000, 2, .1, "%"))):
            field = QDoubleSpinBox(decimals=decimals, singleStep=step, suffix=suffix)
            field.setRange(10 if suffix == "%" else -limit, limit)
            field.setWrapping(suffix == "°")
            field.setKeyboardTracking(False)
            field.setMinimumWidth(theme.px(110))
            field.valueChanged.connect(lambda value, k=column: self.read_field(k, value))
            self.fields.append(field)
            form.addWidget(QLabel(text), 0, column)
            form.addWidget(field, 1, column)
        self.fitButton = QPushButton(tr("Encaixar a partir daqui"), clicked=self.fit, autoDefault=False)
        self.fitButton.setToolTip(tr("Compara as duas fotos perto da posição atual e termina o encaixe.\n"
                                     "Deixe-as antes a menos de 2% da largura da foto uma da outra."))
        form.addWidget(self.fitButton, 1, 4)
        self.resetButton = QPushButton(tr("Voltar ao início"), clicked=self.reset, autoDefault=False)
        form.addWidget(self.resetButton, 1, 5)
        form.setColumnStretch(6, 1)
        layout.addLayout(form)

        self.zoomCheck = QCheckBox(tr("Corrigir diferenças de ampliação"))
        self.zoomCheck.setToolTip(tr("Desligado, a foto só é movida e girada, e nenhum poro muda de tamanho."))
        self.zoomCheck.setChecked(zoom)
        self.zoomCheck.toggled.connect(self.change_zoom)
        layout.addWidget(self.zoomCheck)
        self.followCheck = QCheckBox(tr("Mover junto as fotos seguintes"))
        self.followCheck.setToolTip(tr("Use quando as fotos seguintes já estão alinhadas com esta."))
        self.followCheck.setVisible(index < len(files) - 1)
        layout.addWidget(self.followCheck)

        buttons = QHBoxLayout()
        self.cropCheck = QCheckBox(tr("Recortar a área comum"))
        self.cropCheck.setToolTip(tr("Sem o recorte, as bordas vazias ficam pretas e contam como área escura na porcentagem do modo voxel."))
        self.cropCheck.setChecked(True)
        self.cropCheck.setVisible(choose_crop)
        buttons.addWidget(self.cropCheck)
        buttons.addStretch()
        buttons.addWidget(QPushButton(tr("Cancelar"), clicked=self.reject, autoDefault=False))
        self.applyButton = QPushButton(tr("Aplicar"), clicked=self.accept)
        self.applyButton.setObjectName('primary')
        self.applyButton.setDefault(True)
        buttons.addWidget(self.applyButton)
        layout.addLayout(buttons)

        width, height = size
        self.scene.setSceneRect(QRectF(-width / 2, -height / 2, 2 * width, 2 * height))
        self.moving.set_photo(files[index], [1, 2])
        self.change_other()
        self.set_tool(MOVE)
        self.show_matrix()

    def other(self):
        return self.otherCombo.currentData()

    def set_tool(self, tool):
        self.view.set_tool(tool)
        self.pending = None
        self.show_matrix()

    def change_other(self):
        self.pairs, self.pending = [], None
        self.fixed.set_photo(self.files[self.other()], [0])
        self.fixed.set_matrix(self.matrices[self.other()])
        self.show_matrix()

    # Mudanças de posição

    def set_matrix(self, matrix):
        self.matrix = matrix
        self.show_matrix()

    def shift(self, x, y):
        self.set_matrix(self.matrix + [[0, 0, x], [0, 0, y]])

    def read_field(self, k, value):
        """Só troca o que foi digitado: os outros campos mostram valores arredondados."""
        movement = list(movement_of(self.matrix, self.size))
        movement[k] = value / 100 if k == 3 else value
        self.set_matrix(matrix_of(movement, self.size))

    def change_zoom(self, on):
        if on or abs(movement_of(self.matrix, self.size)[3] - 1) < 1e-9:
            self.fit_pairs() if on and len(self.pairs) > 1 else self.show_matrix()
        else:
            self.set_matrix(matrix_of((*movement_of(self.matrix, self.size)[:3], 1), self.size))

    def reset(self):
        self.pairs, self.pending = [], None
        self.set_matrix(self.start)
        if not self.zoomCheck.isChecked():
            self.change_zoom(False)

    def clear_points(self):
        self.pairs, self.pending = [], None
        self.show_matrix()

    def mark_point(self, point):
        """O primeiro clique é na foto parada; o segundo, no mesmo detalhe desta."""
        place = np.array([point.x(), point.y()]) - 0.5
        if self.pending is None:
            self.pending = place
            self.show_matrix()
            return
        other = _apply(_invert(self.matrices[self.other()]), self.pending)
        self.pairs.append((other, _apply(_invert(self.matrix), place)))
        self.pending = None
        self.fit_pairs()

    def fit_pairs(self):
        targets, points = self.pair_places()[0], np.array([b for _, b in self.pairs])
        if len(points) > 1 and np.ptp(points, axis=0).max() > 1:
            self.set_matrix(fit_points(points, targets, self.zoomCheck.isChecked()))
        else:       # Um ponto só move a foto
            self.shift(*(targets[-1] - _apply(self.matrix, points[-1])))

    def pair_places(self):
        """Onde os pontos das duas fotos estão agora: (na parada, nesta)."""
        fixed, moving = (np.array(side).reshape(-1, 2) for side in ([a for a, _ in self.pairs],
                                                                   [b for _, b in self.pairs]))
        return _apply(self.matrices[self.other()], fixed), _apply(self.matrix, moving)

    def fit(self):
        i, k = self.index, self.other()
        paths, matrices, zoom = (self.files[k], self.files[i]), (self.matrices[k], self.matrix), self.zoomCheck.isChecked()
        try:
            found = background.run(lambda progress: fit_from(*paths, *matrices, zoom), self,
                                   tr("Comparando as imagens..."))
        except Exception as error:
            self.show_matrix(tr("Não foi possível alinhar:\n{error}", error=error))
            return
        if found is None:
            self.show_matrix(tr("Poucas regiões coincidem perto desta posição. Aproxime mais as fotos e tente de novo."))
        else:
            self.matrix = found[0]
            self.show_matrix(tr("Encaixada por {n} regiões em comum.", n=found[1]))

    # Tela

    def show_matrix(self, message=None):
        self.moving.set_matrix(self.matrix)
        dx, dy, angle, zoom = movement_of(self.matrix, self.size)
        for field, value in zip(self.fields, (dx, dy, angle, zoom * 100)):
            with QSignalBlocker(field):
                field.setValue(value)
        self.fields[3].setEnabled(self.zoomCheck.isChecked())
        self.clearButton.setVisible(self.view.tool == POINTS)
        self.clearButton.setEnabled(bool(self.pairs) or self.pending is not None)

        marks = []
        fixed, moving = self.pair_places()
        for n, (a, b) in enumerate(zip(fixed, moving), 1):
            marks += [(QPointF(*(a + 0.5)), str(n), "#ff5a4d"), (QPointF(*(b + 0.5)), "", "#35e0e0")]
        if self.pending is not None:
            marks.append((QPointF(*(self.pending + 0.5)), str(len(self.pairs) + 1), "#ff5a4d"))
        self.view.marks = marks if self.view.tool == POINTS else []
        self.view.viewport().update()
        self.helpLabel.setText(message or self.help_text(fixed, moving))

    def help_text(self, fixed, moving):
        if self.view.tool == MOVE:
            return tr("A foto em ciano se move sobre a vermelha, e fica cinza onde as duas coincidem. Arraste, ou use as "
                      "setas do teclado (1 px, ou 10 px com Shift). Botão direito move a visão, e a roda dá zoom.")
        text = (tr("Clique em um detalhe da foto vermelha.") if self.pending is None else
                tr("Agora clique no mesmo detalhe da foto ciano."))
        if len(self.pairs) > 1:
            error = float(np.hypot(*(fixed - moving).T).mean())
            text += " " + tr("{n} pontos, com erro médio de {error} px.", n=len(self.pairs), error=number(error, 1))
        elif self.pairs:
            text += " " + tr("Com dois pontos ou mais, a foto também gira. Escolha pontos distantes entre si.")
        return text

    def result_matrices(self):
        """{posição: matriz} das fotos que mudaram."""
        result = {self.index: self.matrix}
        if self.followCheck.isChecked():
            step = _compose(self.matrix, _invert(self.start))
            for k in range(self.index + 1, len(self.files)):
                result[k] = _compose(step, self.matrices[k])
        return result

    def showEvent(self, event):
        super().showEvent(event)
        self.view.fitInView(self.fixed.sceneBoundingRect(), Qt.KeepAspectRatio)
        self.view.setFocus()
