"""Janela que mede os objetos de cada fase, mostra onde eles estão e diz quanto confiar nos números."""
from html import escape
from pathlib import Path

import numpy as np
from PySide6.QtCore import QAbstractTableModel, QEvent, QItemSelectionModel, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QFileDialog, QFrame,
                               QGraphicsScene, QGraphicsView, QHBoxLayout, QHeaderView, QLabel, QMenu, QMessageBox,
                               QProgressDialog, QPushButton, QScrollArea, QSlider, QSpinBox, QSplitter, QTableView,
                               QTableWidget, QTableWidgetItem, QTabWidget, QToolButton, QVBoxLayout, QWidget)

import i18n
import phases
import theme
from exporting import (ExportError, label_pages, pore_mesh, uniform_slices, write_mesh, write_table, write_tiff)
from i18n import mark, tr
from images_area import number
from panel import NumberSpin, PanelMixin
from photo_view import SCALE
from phases import BAND, BRIGHT, DARK, KINDS, RANGES
from pores import CAUTION, GOOD, POOR, SHAPE_SLICES, WHOLE_SLICES, PoresCancelled, connection, pore_error, reliability, size_classes
from scale import METERS

PORE = (224, 62, 82)            # Objeto contado
# Objetos separados precisam de cores diferentes dos vizinhos, para se ver onde foi o corte
SEPARATED = np.array([PORE, (28, 150, 105), (146, 84, 200), (0, 145, 170), (205, 90, 165), (120, 150, 40)])
IGNORED = (128, 128, 128)       # Objeto que o usuário mandou ignorar
SELECTED = (255, 183, 27)       # O âmbar do programa
EXCLUDED = (40, 110, 200)       # Fora da análise
LEVEL_NAMES = {GOOD: mark("Confiável"), CAUTION: mark("Use com cuidado"), POOR: mark("Não confiável")}
LEVEL_COLORS = {GOOD: '#2e8b57', CAUTION: '#d08a00', POOR: '#c0392b'}
MAX_FACES = 1_000_000
OWN_LINKS = 12                  # Quantas fotos com limiar próprio são listadas no painel


def short(value):
    """Número com 3 algarismos significativos: mais do que isso as fotos não sustentam."""
    return number(value, max(0, 2 - int(np.floor(np.log10(abs(value)))))) if value else "0"


def neighbour_colors(analysis):
    """Por objeto, uma posição em SEPARATED que nenhum vizinho maior usa, enquanto houver."""
    chosen = np.arange(len(analysis)) % len(SEPARATED)
    before = {}
    for a, b in zip(analysis.contacts['a'].tolist(), analysis.contacts['b'].tolist()):
        before.setdefault(b, []).append(a)      # a < b: o vizinho maior já tem a sua cor
    for number in sorted(before):
        used = {chosen[other - 1] for other in before[number]}
        free = [k for k in range(len(SEPARATED)) if k not in used]
        if free and chosen[number - 1] in used:
            chosen[number - 1] = free[number % len(free)]
    return chosen


def percent(value):
    return short(100 * value) + " %"


def situation(cut, slices):
    """O que se sabe sobre o volume de um poro, em poucas palavras."""
    if cut:
        return tr("Cortado: volume mínimo")
    if slices < 2:
        return tr("Uma fatia: sem estimativa")
    return tr("Inteiro, erro de até {error} %", error=round(100 * pore_error(slices)))


def pore_columns(unit):
    """(título, chave em PoreAnalysis.pores, explicação) de cada coluna numérica."""
    return (
        (tr("Volume ({unit}³)", unit=unit), 'volume', tr("Soma de área × espessura das fatias do objeto")),
        (tr("Diâmetro equivalente ({unit})", unit=unit), 'diameter', tr("Diâmetro da esfera de mesmo volume")),
        (tr("Camadas"), 'layers', tr("Em quantas fotos o objeto aparece")),
        (tr("Maior área ({unit}²)", unit=unit), 'max_area', tr("Área do objeto na foto em que ele é maior")),
        (tr("Eixo maior ({unit})", unit=unit), 'major', tr("Eixos do elipsoide de mesmo volume e inércia")),
        (tr("Eixo médio ({unit})", unit=unit), 'middle', tr("Eixos do elipsoide de mesmo volume e inércia")),
        (tr("Eixo menor ({unit})", unit=unit), 'minor', tr("Eixos do elipsoide de mesmo volume e inércia")),
        (tr("Inclinação (°)"), 'tilt', tr("Ângulo do eixo maior com o plano das fotos: 0 deitado, 90 em pé")),
        (tr("Direção na foto (°)"), 'azimuth', tr("Ângulo do eixo maior na foto: 0 na horizontal, 90 na vertical")),
        (tr("Alongamento"), 'elongation', tr("Eixo maior dividido pelo médio. Uma fibra tem um valor alto")),
        (tr("X ({unit})", unit=unit), 'x', tr("Centro do objeto na área analisada")),
        (tr("Y ({unit})", unit=unit), 'y', tr("Centro do objeto na área analisada")),
        (tr("Z ({unit})", unit=unit), 'z', tr("Centro do objeto, a partir da primeira camada analisada")),
        (tr("Vizinhos"), 'neighbours', tr("Com quantos objetos encostados ele tem ligação. Precisa de Separar objetos encostados")),
        (tr("Rede"), 'network', tr("Objetos com o mesmo número se tocam. A rede 1 é a de maior volume")),
    )


class PoreTable(QAbstractTableModel):
    """Tabela dos poros. Lê direto dos arrays: dezenas de milhares de linhas não pesam."""

    def __init__(self):
        super().__init__()
        self.analysis, self.columns, self.ignored = None, (), set()
        self.order = np.arange(0)

    def set_analysis(self, analysis, unit, ignored):
        self.beginResetModel()
        self.analysis, self.columns, self.ignored = analysis, pore_columns(unit), ignored
        self.order = np.arange(len(analysis) if analysis else 0)
        self.endResetModel()

    def rowCount(self, parent=None):
        return len(self.order)

    def columnCount(self, parent=None):
        return len(self.columns) + 2 if self.columns else 0

    def number(self, row):
        return int(self.order[row]) + 1

    def row_of(self, number):
        return int(np.flatnonzero(self.order == number - 1)[0])

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation != Qt.Horizontal or role not in (Qt.DisplayRole, Qt.ToolTipRole) or not self.columns:
            return None
        if section == 0:
            return tr("Nº") if role == Qt.DisplayRole else tr("O mesmo número do mapa exportado")
        if section == 1:
            return tr("Situação") if role == Qt.DisplayRole else tr(
                "Quanto se sabe sobre o volume. O erro é o da amostragem de um elipsoide pelas fatias.")
        title, _, tip = self.columns[section - 2]
        return title if role == Qt.DisplayRole else tip

    def data(self, index, role=Qt.DisplayRole):
        number, column = self.number(index.row()), index.column()
        if role == Qt.TextAlignmentRole:
            return int(Qt.AlignVCenter | (Qt.AlignLeft if column == 1 else Qt.AlignRight))
        if role == Qt.ForegroundRole and number in self.ignored:
            return QBrush(QColor(theme.current.muted))
        if role != Qt.DisplayRole:
            return None
        if column == 0:
            return number
        pores, i = self.analysis.pores, number - 1
        if column == 1:
            return tr("Ignorado") if number in self.ignored else situation(pores['cut'][i], pores['slices'][i])
        key = self.columns[column - 2][1]
        if key == 'tilt' and pores['layers'][i] < 2:
            return "–"
        return int(pores[key][i]) if key in ('layers', 'neighbours', 'network') else short(float(pores[key][i]))

    def sort(self, column, order=Qt.AscendingOrder):
        if self.analysis is None:
            return
        pores = self.analysis.pores
        if column == 0:
            values = np.arange(len(self.analysis))
        elif column == 1:
            values = np.where(pores['cut'], 0, pores['slices'])
        else:
            values = pores[self.columns[column - 2][1]]
        self.layoutAboutToBeChanged.emit()
        ranking = np.argsort(values, kind='stable')
        self.order = ranking if order == Qt.AscendingOrder else ranking[::-1]
        self.layoutChanged.emit()


class ContactTable(QAbstractTableModel):
    """Tabela das ligações entre objetos encostados."""
    KEYS = ('a', 'b', 'width', 'area', 'ratio')

    def __init__(self):
        super().__init__()
        self.columns, self.titles, self.order = {}, contact_titles(""), np.arange(0)

    def set_contacts(self, contacts, unit, ignored=()):
        self.beginResetModel()
        self.titles, self.columns = contact_titles(unit), contacts or {}
        used = ~(np.isin(contacts['a'], list(ignored)) | np.isin(contacts['b'], list(ignored))) if contacts else ()
        self.order = np.flatnonzero(used)
        self.endResetModel()

    def rowCount(self, parent=None):
        return len(self.order)

    def columnCount(self, parent=None):
        return len(self.KEYS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role in (Qt.DisplayRole, Qt.ToolTipRole):
            return self.titles[section][role == Qt.ToolTipRole]
        return None

    def data(self, index, role=Qt.DisplayRole):
        if role == Qt.TextAlignmentRole:
            return int(Qt.AlignVCenter | Qt.AlignRight)
        if role != Qt.DisplayRole:
            return None
        key = self.KEYS[index.column()]
        value = self.columns[key][self.order[index.row()]]
        return int(value) if key in 'ab' else short(float(100 * value if key == 'ratio' else value))

    def sort(self, column, order=Qt.AscendingOrder):
        if not self.columns:
            return
        self.layoutAboutToBeChanged.emit()
        ranking = self.order[np.argsort(self.columns[self.KEYS[column]][self.order], kind='stable')]
        self.order = ranking if order == Qt.AscendingOrder else ranking[::-1]
        self.layoutChanged.emit()


def contact_titles(unit):
    return ((tr("Objeto"), tr("Número na tabela de objetos")), (tr("Encosta em"), tr("Número na tabela de objetos")),
            (tr("Largura do pescoço ({unit})", unit=unit), tr("A menor largura do caminho entre os dois, medida nas fotos")),
            (tr("Área da ligação ({unit}²)", unit=unit), tr("Área da seção que separa os dois objetos")),
            (tr("Pescoço / objeto (%)"), tr("Largura do pescoço em relação à do menor dos dois objetos")))


class LayerView(QGraphicsView):
    """Foto da camada com os poros pintados. Clique escolhe um poro; em modo de região, arraste."""
    clicked = Signal(int, int)
    region_drawn = Signal(QRectF)

    def __init__(self):
        super().__init__()
        self.setScene(QGraphicsScene(self))
        self.photo, self.overlay = self.scene().addPixmap(QPixmap()), self.scene().addPixmap(QPixmap())
        self.frame = self.scene().addRect(QRectF(), QPen(QColor(*EXCLUDED), 0))
        self.setObjectName('viewer')
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setRenderHint(QPainter.SmoothPixmapTransform)
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.drawing, self.start, self.pressed, self.fitted = False, None, None, True

    def set_photo(self, gray):
        gray = np.ascontiguousarray(gray)
        h, w = gray.shape
        self.photo.setPixmap(QPixmap.fromImage(QImage(gray.data, w, h, w, QImage.Format_Grayscale8)))
        if self.scene().sceneRect() != QRectF(0, 0, w, h):
            self.scene().setSceneRect(0, 0, w, h)
            self.fit()

    def set_overlay(self, colors, x=0, y=0):
        """colors: array (altura, largura) de cores ARGB, ou None."""
        if colors is None:
            self.overlay.setPixmap(QPixmap())
            return
        h, w = colors.shape
        self.overlay.setPixmap(QPixmap.fromImage(
            QImage(np.ascontiguousarray(colors).data, w, h, 4 * w, QImage.Format_ARGB32)))
        self.overlay.setPos(x, y)

    def set_drawing(self, active):
        self.drawing = active
        self.setDragMode(QGraphicsView.NoDrag if active else QGraphicsView.ScrollHandDrag)
        self.viewport().setCursor(Qt.CrossCursor if active else Qt.ArrowCursor)

    def fit(self):
        self.fitInView(self.scene().sceneRect(), Qt.KeepAspectRatio)
        self.fitted = True

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.fitted:
            self.fit()

    def wheelEvent(self, event):
        factor = 1.25 if event.angleDelta().y() > 0 else 0.8
        if 0.02 < self.transform().m11() * factor < 40:
            self.scale(factor, factor)
            self.fitted = False

    def mousePressEvent(self, event):
        self.pressed = event.position().toPoint()
        if self.drawing and event.button() == Qt.LeftButton:
            self.start = self.mapToScene(event.position().toPoint())
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.start is not None:
            self.frame.setRect(QRectF(self.start, self.mapToScene(event.position().toPoint())).normalized())
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        if self.start is not None:
            area = QRectF(self.start, self.mapToScene(event.position().toPoint())).normalized() & self.scene().sceneRect()
            self.start = None
            self.frame.setRect(QRectF())
            if area.width() >= 2 and area.height() >= 2:
                self.region_drawn.emit(area)
        elif self.pressed is not None and event.button() == Qt.LeftButton and \
                (event.position().toPoint() - self.pressed).manhattanLength() < 4:
            point = self.mapToScene(event.position().toPoint())
            self.clicked.emit(int(np.floor(point.x())), int(np.floor(point.y())))


class SizeChart(QWidget):
    """Quantos poros há em cada faixa de diâmetro. As faixas crescem em progressão geométrica."""

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(theme.px(150))
        self.counts, self.edges, self.unit = np.zeros(0), np.zeros(1), ""

    def set_values(self, diameters, unit):
        self.unit = unit
        self.counts, self.edges = size_classes(diameters)
        self.update()

    def paintEvent(self, _):
        painter = QPainter(self)
        painter.setPen(QColor(theme.current.text))
        line = painter.fontMetrics().height()
        if not len(self.counts):
            painter.drawText(self.rect(), Qt.AlignCenter, tr("Nenhum objeto para mostrar"))
            return
        area = QRectF(self.rect()).adjusted(theme.px(24), 2 * line, -theme.px(24), -2.4 * line)
        painter.drawText(QRectF(0, 0, self.width(), 1.5 * line), Qt.AlignCenter, tr("Número de objetos por tamanho"))
        painter.drawText(QRectF(0, self.height() - 1.2 * line, self.width(), line), Qt.AlignCenter,
                         tr("Diâmetro equivalente ({unit})", unit=self.unit))
        step = area.width() / len(self.counts)
        last_label = -1e9
        for i, count in enumerate(self.counts):
            height = area.height() * count / self.counts.max()
            bar = QRectF(area.left() + i * step + 1, area.bottom() - height, step - 2, height)
            painter.fillRect(bar, QColor(theme.current.accent_text))
            if count:
                painter.drawText(QRectF(bar.center().x() - 60, bar.top() - line, 120, line), Qt.AlignCenter, str(count))
        painter.setPen(QColor(theme.current.border))
        painter.drawLine(area.bottomLeft(), area.bottomRight())
        painter.setPen(QColor(theme.current.text))
        for i, edge in enumerate(self.edges):
            text, x = short(float(edge)), area.left() + i * step
            width = painter.fontMetrics().horizontalAdvance(text)
            if x - width / 2 > last_label + 8:
                painter.drawText(QPointF(x - width / 2, area.bottom() + line), text)
                last_label = x + width / 2


class PoresWindow(PanelMixin, QDialog):
    """
    Cada fase tem a sua medição. analysis, summary e ignored são sempre os da fase escolhida.

    volume: o VolumeWidget, de onde vêm as fotos, o limiar, os cortes e a escala.
    images: a ImagesArea, que sabe o nome de cada foto e como ela foi recortada ou alinhada.
    state: dict guardado no projeto (ver phases.load_state); é alterado aqui.
    refresh: função que leva ao volume o que mudou nas fotos.
    """

    volume = None       # O Qt avisa mudanças da janela antes de __init__ terminar

    def __init__(self, volume, images, state, refresh, parent=None):
        super().__init__(parent, Qt.Window)
        self.setWindowTitle(tr("Medir objetos"))
        self.volume, self.images, self.state, self.refresh = volume, images, state, refresh
        self.index, self.results, self.unit = 0, {}, "px"      # Fase escolhida e as já medidas: {posição: Result}
        self.selected, self.photos, self.geometry = None, None, None
        self.dropped_thresholds = {}    # Limiar próprio desligado, para voltar se for ligado de novo

        self.table_model = PoreTable()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._build_panel())
        splitter = QSplitter(Qt.Vertical)
        splitter.addWidget(self._build_photo())
        splitter.addWidget(self._build_tabs())
        splitter.setSizes([600, 400])
        layout.addWidget(splitter, stretch=1)
        screen = QApplication.primaryScreen().availableGeometry()
        self.resize(min(theme.px(1240), int(screen.width() * 0.95)), min(theme.px(860), int(screen.height() * 0.9)))

        volume.threshold_spin.valueChanged.connect(self.sync_threshold)
        volume.histogram.released.connect(self.sync_threshold)     # Arrastar não avisa pelo campo
        self.load_photos()

    # Fases

    @property
    def phase(self):
        return self.state['phases'][self.index]

    @property
    def result(self):
        return self.results.get(self.index)

    @property
    def analysis(self):
        return self.result and self.result.analysis

    @property
    def summary(self):
        return self.result and self.result.summary

    @property
    def ignored(self):
        return self.result.ignored if self.result else set()

    def fill_phases(self):
        """Refaz a lista de fases e mostra a escolhida."""
        self.phaseList.blockSignals(True)
        self.phaseList.clear()
        for phase in self.state['phases']:
            self.phaseList.addItem(phases.phase_title(phase))
        self.phaseList.setCurrentIndex(self.index)
        self.phaseList.blockSignals(False)
        self.show_phase()

    def show_phase(self):
        """Põe nos campos o que está guardado da fase escolhida."""
        phase = self.phase
        fields = (self.nameCombo, self.phaseCombo, self.lowSpin, self.highSpin, self.lowSlider, self.highSlider,
                  self.minimumSpin, self.splitCheck, self.neckSpin)
        for field in fields:
            field.blockSignals(True)
        self.nameCombo.setCurrentIndex(self.nameCombo.findData(phase['kind']))
        self.nameCombo.setEditText(phases.phase_title(phase))
        self.phaseCombo.setCurrentIndex(self.phaseCombo.findData(phase['select']))
        for spin, slider, value in ((self.lowSpin, self.lowSlider, phase['low']),
                                    (self.highSpin, self.highSlider, phase['high'])):
            spin.setValue(value)
            slider.setValue(value)
        self.minimumSpin.setValue(phase['min_voxels'])
        self.splitCheck.setChecked(phase['split'])
        self.neckSpin.setValue(phase['neck'])
        for field in fields:
            field.blockSignals(False)
        band = phase['select'] == BAND
        self.bandBox.setVisible(band)
        self.thresholdBox.setVisible(not band)
        self.invertButton.setVisible(not band)
        self.neckBox.setVisible(phase['split'])
        self.deletePhaseButton.setEnabled(len(self.state['phases']) > 1)
        self.measureAllButton.setVisible(len(self.state['phases']) > 1)

    def choose_phase(self, index):
        self.index, self.selected = index, None
        self.show_phase()
        self.show_result()

    def add_phase(self):
        """Fase nova, na maior faixa de tons que ainda não é de nenhuma."""
        low, high = phases.free_band(self.state['phases'], self.volume.threshold_spin.value())
        self.state['phases'].append(phases.new_phase('objects', BAND, low, high))
        self.index, self.selected = len(self.state['phases']) - 1, None
        self.fill_phases()
        self.show_result()

    def ask_delete_phase(self):
        name = phases.phase_title(self.phase)
        if QMessageBox.question(self, tr("Apagar a fase"), tr("Apagar a fase {name} e o resultado dela?", name=name)
                                ) != QMessageBox.Yes:
            return
        dark = self.phase['select'] == DARK
        del self.state['phases'][self.index]
        # As de trás andam uma posição. Sem a fase escura, as indentações das outras são achadas de outro jeito
        self.results = {} if dark else {k - (k > self.index): r for k, r in self.results.items() if k != self.index}
        self.index, self.selected = max(0, self.index - 1), None
        self.fill_phases()
        self.show_result()

    def rename_phase(self):
        """Um dos nomes sugeridos fica no idioma da tela; qualquer outro texto fica como foi escrito."""
        text = self.nameCombo.currentText().strip()
        kind = next((key for key, name in KINDS.items() if tr(name) == text), None)
        if kind or text:
            self.phase.update(kind=kind or self.phase['kind'], name="" if kind else text)
        self.fill_phases()
        self.show_results()

    def show_result(self):
        """Tabelas, textos e foto da fase escolhida."""
        self.table_model.set_analysis(self.analysis, self.unit, self.ignored)
        if self.analysis:
            self.table.horizontalHeader().setSortIndicator(0, Qt.AscendingOrder)
            self.table.resizeColumnsToContents()
        self.show_results()
        self.show_layer()

    # Construção

    def _text(self, layout, name=''):
        """Como _note(), com texto que pode ser copiado."""
        label = self._note(layout, name)
        label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        return label

    def _build_panel(self):
        page = QWidget()
        page.setObjectName('panelBody')
        column = QVBoxLayout(page)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)

        self._build_missing(column)

        section = self._section(column, tr("O que medir"))
        self.phaseList = QComboBox()
        self.phaseList.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.phaseList.setToolTip(tr("Uma fase é uma parte do material com a sua faixa de tons: poros, inclusões, fibras, grãos..."))
        self.addPhaseButton = self._button(tr("Nova fase"), self.add_phase, tr("Mede também outra faixa de tons."))
        self.deletePhaseButton = self._trash_button(self.ask_delete_phase, tr("Apagar esta fase"))
        row = QHBoxLayout()
        row.addWidget(self.phaseList, stretch=1)
        row.addWidget(self.addPhaseButton)
        row.addWidget(self.deletePhaseButton)
        section.addLayout(row)
        self.nameCombo = QComboBox()
        self.nameCombo.setEditable(True)
        self.nameCombo.setInsertPolicy(QComboBox.NoInsert)
        self.nameCombo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.nameCombo.setToolTip(tr("Escolha um nome ou escreva outro. Ele aparece no resultado e nas tabelas."))
        for key, name in KINDS.items():
            self.nameCombo.addItem(tr(name), key)
        row = QHBoxLayout()
        row.addWidget(QLabel(tr("Nome")))
        row.addWidget(self.nameCombo, stretch=1)
        section.addLayout(row)
        self.phaseCombo = QComboBox()
        for key, name in RANGES.items():
            self.phaseCombo.addItem(tr(name), key)
        # Sem isto, o texto mais longo não deixaria espaço para o botão
        self.phaseCombo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.phaseCombo.setMinimumContentsLength(10)
        row = QHBoxLayout()
        row.addWidget(self.phaseCombo, stretch=1)
        self.invertButton = self._button(
            tr("Inverter"), lambda: self.phaseCombo.setCurrentIndex(1 - self.phaseCombo.currentIndex()),
            tr("Troca entre medir o que é mais escuro e o que é mais claro que o limiar. As fotos não mudam."))
        row.addWidget(self.invertButton)
        section.addLayout(row)

        self.bandBox = QWidget()
        rows = QVBoxLayout(self.bandBox)
        rows.setContentsMargins(0, 0, 0, 0)
        (self.lowSlider, self.lowSpin), (self.highSlider, self.highSpin) = (
            self._tone_row(rows, text) for text in (tr("Do tom"), tr("Até o tom")))
        section.addWidget(self.bandBox)

        self.thresholdBox = QWidget()
        outer, section = section, QVBoxLayout(self.thresholdBox)
        section.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self.thresholdBox)
        # O nome diz sempre o que o controle muda: todas as fotos ou só a que está à mostra
        self.thresholdLabel = QLabel()
        section.addWidget(self.thresholdLabel)
        row = QHBoxLayout()
        self.thresholdSlider = QSlider(Qt.Horizontal)
        self.thresholdSpin = QSpinBox()
        for widget in (self.thresholdSlider, self.thresholdSpin):
            widget.setRange(0, 255)
            widget.setValue(self.volume.threshold_spin.value())
        self.thresholdSpin.setKeyboardTracking(False)
        self.thresholdSpin.setToolTip(tr("Tom de cinza que separa o escuro do claro. É o mesmo da área Volume."))
        row.addWidget(self.thresholdSlider, stretch=1)
        row.addWidget(self.thresholdSpin)
        section.addLayout(row)
        self.ownCheck = QCheckBox(tr("Só nesta foto"))
        self.ownCheck.setToolTip(tr("Marque para dar um limiar próprio à foto que está à mostra. As outras seguem o geral.\n"
                                    "Desmarque para ela voltar a seguir o geral. Os voxels e a malha exportada acompanham."))
        section.addWidget(self.ownCheck)
        self.ownList = self._note(section)
        self.ownList.setTextInteractionFlags(Qt.TextBrowserInteraction)
        self.ownList.linkActivated.connect(lambda layer: self.layerSlider.setValue(int(layer)))
        self.clearOwnButton = self._button(tr("Todas seguem o geral"), self.clear_own_thresholds,
                                           tr("Apaga os limiares próprios de todas as fotos."))
        section.addWidget(self.clearOwnButton)
        section = outer
        row = QHBoxLayout()
        row.addWidget(QLabel(tr("Menor tamanho")), stretch=1)
        self.minimumSpin = QSpinBox()
        self.minimumSpin.setRange(1, 1_000_000)
        self.minimumSpin.setSuffix(" px")
        self.minimumSpin.setToolTip(tr("Total de px somando as fotos em que o objeto aparece. Abaixo disso, conta como ruído."))
        row.addWidget(self.minimumSpin)
        section.addLayout(row)
        self.splitCheck = QCheckBox(tr("Separar objetos encostados"))
        self.splitCheck.setToolTip(tr("Corta os objetos onde eles ficam estreitos e mede a ligação entre eles.\n"
                                      "A fração em volume não muda, só a contagem e o tamanho de cada um."))
        section.addWidget(self.splitCheck)
        self.neckBox = QWidget()
        row = QHBoxLayout(self.neckBox)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(QLabel(tr("Pescoço menor que")), stretch=1)
        self.neckSpin = QSpinBox()
        self.neckSpin.setRange(10, 95)
        self.neckSpin.setSingleStep(5)
        self.neckSpin.setSuffix(" %")
        self.neckSpin.setKeyboardTracking(False)
        self.neckSpin.setToolTip(tr("Largura do ponto mais estreito em relação à do menor dos dois objetos.\n"
                                    "Um valor maior separa mais. Confira na foto se nenhum objeto foi partido."))
        row.addWidget(self.neckSpin)
        section.addWidget(self.neckBox)

        section = self._section(column, tr("O que deixar de fora"))
        self.marksCheck = QCheckBox(tr("Indentações e barra de escala"))
        self.marksCheck.setToolTip(tr("Reconhece as marcas quadradas que aparecem no mesmo lugar em duas fotos ou mais.\n"
                                      "A região delas sai da análise em todas as camadas."))
        self.marksCheck.setChecked(self.state['skip_marks'])
        self.outsideCheck = QCheckBox(tr("Fundo fora da amostra"))
        self.outsideCheck.setToolTip(tr("Tira a resina ou o preto que cobre um lado da foto."))
        self.outsideCheck.setChecked(self.state['skip_outside'])
        section.addWidget(self.marksCheck)
        section.addWidget(self.outsideCheck)
        self.regionButton = QPushButton(tr("Marcar região na foto"))
        self.regionButton.setCheckable(True)
        self.regionButton.setToolTip(tr("Arraste sobre a foto. A região sai da análise em todas as camadas."))
        section.addWidget(self.regionButton)
        self.clearRegionsButton = QPushButton()
        section.addWidget(self.clearRegionsButton)

        self.measureButton = QPushButton(tr("Medir"))
        self.measureButton.setObjectName('primary')
        section.addWidget(self.measureButton)
        self.measureAllButton = self._button(tr("Medir todas as fases"), lambda: self.measure_or_explain(True))
        section.addWidget(self.measureAllButton)
        self.noteLabel = self._text(section, 'warning')

        section = self._section(column, tr("Resultado"))
        self.resultLabel = self._text(section)
        self.intervalNote = self._note(section)
        self.intervalNote.setText(tr("Intervalo de 95 %: a faixa onde o valor real deve estar. "
                                     "Quanto mais estreita, mais certo é o número."))
        self.exportButton = QToolButton()
        self.exportButton.setText(tr("Exportar"))
        self.exportButton.setPopupMode(QToolButton.InstantPopup)
        menu = QMenu(self.exportButton)
        menu.addAction(tr("Tabelas (CSV)…"), self.export_tables)
        menu.addAction(tr("Mapa dos objetos (TIFF)…"), self.export_labels)
        menu.addAction(tr("Malha 3D dos objetos (STL, PLY)…"), self.export_mesh)
        self.exportButton.setMenu(menu)
        section.addWidget(self.exportButton)
        column.addStretch()

        self.phaseList.currentIndexChanged.connect(self.choose_phase)
        self.nameCombo.lineEdit().editingFinished.connect(self.rename_phase)
        self.nameCombo.activated.connect(self.rename_phase)
        self.phaseCombo.currentIndexChanged.connect(self.on_phase_changed)
        for slider, spin in ((self.lowSlider, self.lowSpin), (self.highSlider, self.highSpin)):
            slider.valueChanged.connect(spin.setValue)
            spin.valueChanged.connect(slider.setValue)
        self.lowSpin.valueChanged.connect(lambda tone: self.change_band(tone, max(tone, self.highSpin.value())))
        self.highSpin.valueChanged.connect(lambda tone: self.change_band(min(tone, self.lowSpin.value()), tone))
        self.minimumSpin.valueChanged.connect(self.on_phase_changed)
        self.splitCheck.toggled.connect(self.on_phase_changed)
        self.neckSpin.valueChanged.connect(self.on_phase_changed)
        self.marksCheck.toggled.connect(self.on_setting_changed)
        self.outsideCheck.toggled.connect(self.on_setting_changed)
        self.thresholdSlider.valueChanged.connect(self.thresholdSpin.setValue)
        self.thresholdSpin.valueChanged.connect(self.on_threshold_edited)
        self.ownCheck.toggled.connect(self.on_own_toggled)
        self.regionButton.toggled.connect(lambda on: self.view.set_drawing(on))
        self.clearRegionsButton.clicked.connect(self.clear_regions)
        self.measureButton.clicked.connect(lambda: self.measure_or_explain())
        self.fill_phases()

        scroll = QScrollArea()
        scroll.setObjectName('panel')
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setFixedWidth(theme.px(312))
        scroll.setWidget(page)
        self.panel = scroll
        return scroll

    def _tone_row(self, layout, text):
        slider, spin = QSlider(Qt.Horizontal), QSpinBox()
        for widget in (slider, spin):
            widget.setRange(0, 255)
        spin.setKeyboardTracking(False)
        label = QLabel(text)
        label.setMinimumWidth(theme.px(62))
        row = QHBoxLayout()
        row.addWidget(label)
        row.addWidget(slider, stretch=1)
        row.addWidget(spin)
        layout.addLayout(row)
        return slider, spin

    def _build_missing(self, column):
        """O que ainda falta para medir, para resolver aqui mesmo. Cada linha só aparece se fizer falta."""
        self.missingBox = QWidget()
        rows = QVBoxLayout(self.missingBox)
        rows.setContentsMargins(0, 0, 0, 0)
        section = self._section(rows, tr("Falta para medir"))

        self.grayButton = self._button(
            tr("Converter para escala de cinza"), self.convert,
            tr("Converte todas as imagens. Só Voltar às originais traz as cores de volta."))
        section.addWidget(self.grayButton)

        self.pixelBox = QWidget()
        inner = QVBoxLayout(self.pixelBox)
        inner.setContentsMargins(0, 0, 0, 0)
        inner.addWidget(QLabel(tr("Tamanho do pixel")))
        self.pixelSpin = NumberSpin()
        self.pixelSpin.setDecimals(6)
        self.pixelSpin.setRange(0, 1_000_000)
        self.pixelSpin.setSpecialValueText(tr("não definido"))
        self.pixelUnit = QComboBox()
        self.pixelUnit.addItems(list(METERS))
        self.pixelUnit.setCurrentText('μm')
        self._row(inner, self.pixelSpin, self.pixelUnit)
        inner.addWidget(self._button(tr("Ler a barra da foto"), self.go_to_scale))
        section.addWidget(self.pixelBox)

        self.heightsButton = self._button(tr("Preencher as alturas"), self.go_to_heights,
                                          tr("Abre a área Imagens, onde fica a altura de cada foto."))
        section.addWidget(self.heightsButton)

        self.heightUnitBox = QWidget()
        inner = QVBoxLayout(self.heightUnitBox)
        inner.setContentsMargins(0, 0, 0, 0)
        self.heightUnit = QComboBox()
        self.heightUnit.addItem(tr("não definida"), "")
        for unit in METERS:
            self.heightUnit.addItem(unit, unit)
        inner.addWidget(QLabel(tr("Unidade das alturas")))
        inner.addWidget(self.heightUnit)
        section.addWidget(self.heightUnitBox)
        column.addWidget(self.missingBox)

    def _build_photo(self):
        box = QWidget()
        layout = QVBoxLayout(box)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        strip = QFrame()
        strip.setObjectName('tools')
        row = QHBoxLayout(strip)
        self.layerLabel = QLabel()
        self.layerLabel.setMinimumWidth(theme.px(150))
        self.layerSlider = QSlider(Qt.Horizontal)
        self.layerSlider.setPageStep(1)
        self.layerSlider.valueChanged.connect(self.show_layer)
        self.paintCheck = QCheckBox(tr("Pintar objetos"))
        self.paintCheck.setChecked(True)
        self.paintCheck.toggled.connect(self.show_layer)
        row.addWidget(self.layerLabel)
        row.addWidget(self.layerSlider, stretch=1)
        row.addWidget(self.paintCheck)
        row.addWidget(QPushButton(tr("Foto inteira"), clicked=lambda: self.view.fit()))
        layout.addWidget(strip)
        self.view = LayerView()
        self.view.clicked.connect(self.pick)
        self.view.region_drawn.connect(self.add_region)
        layout.addWidget(self.view, stretch=1)
        return box

    def _build_tabs(self):
        tabs = QTabWidget()

        page = QWidget()
        layout = QVBoxLayout(page)
        self.reliabilityLabel = self._text(layout)
        layout.addStretch()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(page)
        tabs.addTab(scroll, tr("Confiabilidade"))

        page = QWidget()
        layout = QVBoxLayout(page)
        self.table = QTableView()
        self.table.setModel(self.table_model)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSortingEnabled(True)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.table.selectionModel().currentRowChanged.connect(self.on_row_changed)
        layout.addWidget(self.table)
        row = QHBoxLayout()
        self.ignoreButton = QPushButton(tr("Ignorar os selecionados"))
        self.ignoreButton.setToolTip(tr("Não é desta fase? Ele sai da conta, e o lugar dele também sai do volume analisado."))
        self.ignoreButton.clicked.connect(lambda: self.set_ignored(True))
        self.restoreButton = QPushButton(tr("Voltar a contar"))
        self.restoreButton.clicked.connect(lambda: self.set_ignored(False))
        row.addWidget(self.ignoreButton)
        row.addWidget(self.restoreButton)
        row.addStretch()
        layout.addLayout(row)
        tabs.addTab(page, tr("Objetos"))

        self.chart = SizeChart()
        tabs.addTab(self.chart, tr("Tamanhos"))

        page = QWidget()
        layout = QVBoxLayout(page)
        self.connectionLabel = self._text(layout)
        self.contact_model = ContactTable()
        self.contactTable = QTableView()
        self.contactTable.setModel(self.contact_model)
        self.contactTable.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.contactTable.setSortingEnabled(True)
        self.contactTable.verticalHeader().hide()
        self.contactTable.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        layout.addWidget(self.contactTable, stretch=1)
        tabs.addTab(page, tr("Ligações"))

        page = QWidget()
        layout = QVBoxLayout(page)
        titles = (tr("Fase"), tr("Tons"), tr("Fração em volume"), tr("Intervalo de 95 %"), tr("Objetos"),
                  tr("Diâmetro mediano"), tr("Confiança"))
        self.phaseTable = QTableWidget(0, len(titles))
        self.phaseTable.setHorizontalHeaderLabels(titles)
        self.phaseTable.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.phaseTable.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.phaseTable.verticalHeader().hide()
        self.phaseTable.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.phaseTable.cellClicked.connect(lambda row, _: self.phaseList.setCurrentIndex(row))
        layout.addWidget(self.phaseTable, stretch=1)
        self.phaseNote = self._text(layout)
        tabs.addTab(page, tr("Fases"))
        self.tabs = tabs
        return tabs

    # Fotos e regiões

    def load_photos(self):
        """Pega do volume as fotos atuais. O resultado anterior sai se elas, a escala ou as alturas mudaram."""
        self.refresh()
        manager, geometry = self.volume.manager, self.volume.real_geometry()
        if geometry is not None:
            dx, dy, thickness, unit = geometry
            geometry = (dx, dy, tuple(thickness), unit)
        if manager.volume is self.photos and geometry == self.geometry:
            return
        self.photos, self.geometry = manager.volume, geometry
        self.clear_analysis()
        ready = self.photos is not None and manager.is_grayscale
        self.layerSlider.setRange(0, len(self.photos) - 1 if ready else 0)
        self.show_layer()

    def problem(self):
        """O que impede a medição, já escrito para o usuário, ou ''."""
        if self.photos is None:
            return tr("Abra as fotos antes de medir.")
        missing = self.missing()
        color = "" if 'gray' not in missing else tr("As fotos estão coloridas. Converta para escala de cinza, no alto deste painel.")
        names = [tr(text) for key, text in phases.MISSING.items() if key in missing]
        rest = tr("Para calcular volumes, falta: {items}. Complete no alto deste painel.",
                  items=", ".join(names)) if names else ""
        return " ".join(text for text in (color, rest) if text)

    def missing(self):
        """O que falta: 'gray', 'pixel', 'heights' (valores) e 'unit' (unidade delas)."""
        return set() if self.photos is None else phases.missing(self.volume, self.images)

    def convert(self):
        self.images.run_grayscale()
        self.load_photos()

    def fill_missing(self):
        """Leva ao projeto o que foi preenchido no alto do painel."""
        missing = self.missing()
        if 'pixel' in missing and self.pixelSpin.value():
            self.volume.set_pixel_size(self.pixelSpin.value(), self.pixelUnit.currentText())
        if 'unit' in missing and self.heightUnit.currentData():
            self.images.unitCombo.setCurrentIndex(self.images.unitCombo.findData(self.heightUnit.currentData()))

    def go_to_images(self):
        """Volta à área Imagens. Esta janela fecha para não cobrir a foto; o que foi marcado fica no projeto."""
        self.fill_missing()
        images = self.images
        self.close()
        images.window().show_area(0)
        return images

    def go_to_scale(self):
        self.go_to_images().set_tool(SCALE)

    def go_to_heights(self):
        images = self.go_to_images()
        images.show_image_tab()
        images.heightEdit.setFocus()

    def regions(self):
        return phases.regions(self.images, self.state)

    def add_region(self, area):
        inverse = np.linalg.inv(phases.matrix(self.images))
        corners = inverse @ np.array([(x, y, 1) for x in (area.left(), area.right())
                                      for y in (area.top(), area.bottom())], float).T
        x, y = corners[:2] / corners[2]
        self.state['regions'].append([float(v) for v in (x.min(), y.min(), x.max(), y.max())])
        self.regionButton.setChecked(False)
        self.on_setting_changed()

    def clear_regions(self):
        self.state['regions'].clear()
        self.on_setting_changed()

    # Medição

    def on_setting_changed(self):
        """Algo que vale para todas as fases."""
        self.state.update(skip_marks=self.marksCheck.isChecked(), skip_outside=self.outsideCheck.isChecked())
        self.clear_analysis()
        self.show_layer()

    def on_phase_changed(self, *_):
        """Algo só da fase escolhida. As outras medições continuam valendo."""
        phase, before = self.phase, self.phase['select']
        phase.update(select=self.phaseCombo.currentData(), min_voxels=self.minimumSpin.value(),
                     split=self.splitCheck.isChecked(), neck=self.neckSpin.value())
        if not phase['name'] and {phase['kind'], before, phase['select']} in ({'pores', DARK, BRIGHT},
                                                                              {'particles', DARK, BRIGHT}):
            phase['kind'] = 'particles' if phase['select'] == BRIGHT else 'pores'     # Inverteu: o nome acompanha
        self.selected = None
        if DARK in (before, phase['select']) and before != phase['select']:
            self.results = {}       # A fase escura é a que acha as indentações de todas
        self.results.pop(self.index, None)
        self.fill_phases()
        self.show_result()

    def change_band(self, low, high):
        self.phase.update(low=low, high=high)
        self.on_phase_changed()

    def on_threshold_edited(self, value):
        """O controle muda o limiar da foto à mostra, se ela tem o seu, ou o geral."""
        if self.ownCheck.isChecked():
            self.volume.set_own_threshold(self.photo_name(), value)
            self.sync_threshold()
        else:
            self.volume.threshold_spin.setValue(value)

    def on_own_toggled(self, own):
        """Ligar parte do valor em uso, e desligar volta ao geral. Só há o que medir de novo se o valor mudou."""
        name, before = self.photo_name(), self.thresholdSpin.value()
        if own:
            self.volume.set_own_threshold(name, self.dropped_thresholds.pop(name, before))
        else:
            if before != self.volume.threshold_spin.value():
                self.dropped_thresholds[name] = before
            self.volume.set_own_threshold(name)
        self.show_threshold()
        if self.thresholdSpin.value() != before:
            self.sync_threshold()

    def clear_own_thresholds(self):
        self.volume.clear_own_thresholds()
        self.dropped_thresholds.clear()
        self.sync_threshold()

    def photo_name(self):
        """Nome da foto à mostra, ou None sem fotos."""
        names = self.volume.photo_names
        return names[self.layerSlider.value()] if self.layerSlider.value() < len(names) else None

    def sync_threshold(self, *_):
        """O limiar mudou, aqui ou na área Volume."""
        self.clear_analysis()
        self.show_layer()

    def show_threshold(self):
        """Põe nos controles o limiar que vale para a foto à mostra e lista as que têm o seu."""
        name, own, general = self.photo_name(), self.volume.own_thresholds, self.volume.threshold_spin.value()
        for widget, value in ((self.thresholdSlider, own.get(name, general)),
                              (self.thresholdSpin, own.get(name, general)), (self.ownCheck, name in own)):
            widget.blockSignals(True)
            (widget.setChecked if widget is self.ownCheck else widget.setValue)(value)
            widget.blockSignals(False)
        self.ownCheck.setEnabled(name is not None)
        self.thresholdLabel.setText(tr("Limiar só desta foto (o geral é {value})", value=general) if name in own else
                                    tr("Limiar geral, de todas as fotos") if not own else
                                    tr("Limiar geral, das outras fotos"))

        layers = self.volume.own_layers()
        links = [f'<a href="{i}" style="color:{theme.current.accent_text}">{escape(Path(self.volume.photo_names[i]).stem)}</a>'
                 f' ({value})' for i, value in layers.items()]
        if len(links) > OWN_LINKS:
            links[OWN_LINKS:] = [tr("e mais {n}", n=len(links) - OWN_LINKS)]
        self.ownList.setText(tr("Com limiar próprio: {photos}", photos=", ".join(links)))
        self.ownList.setVisible(bool(layers))
        self.clearOwnButton.setVisible(bool(layers))

    def clear_analysis(self):
        """O que foi medido, em todas as fases, não vale mais."""
        self.results, self.selected = {}, None
        self.table_model.set_analysis(None, self.unit, set())
        self.show_results()

    def measure_or_explain(self, every=False):
        """O botão Medir. Se ainda falta algo, diz o quê: clicar nunca fica sem resposta."""
        self.fill_missing()
        try:
            self.measure(every)
        except Exception as error:
            print(f"Erro ao medir: {error!r}")
            QMessageBox.critical(self, tr("Medir objetos"), tr("Não foi possível medir:\n{error}", error=error))
            return
        problem = self.problem()
        if problem:
            self.panel.ensureWidgetVisible(self.missingBox)
            QMessageBox.information(self, tr("Medir objetos"), problem)

    def measure(self, every=False):
        """Mede a fase escolhida ou, com every, todas."""
        self.load_photos()
        if self.problem():
            self.show_results()
            return
        wanted = range(len(self.state['phases'])) if every else [self.index]

        progress = QProgressDialog(tr("Medindo…"), tr("Cancelar"), 0, 0, self)
        progress.setWindowModality(Qt.WindowModal)
        progress.setMinimumDuration(400)

        def on_progress(done, total):
            progress.setMaximum(total)
            progress.setValue(done)
            QApplication.processEvents()
            return not progress.wasCanceled()

        try:
            for index in wanted:
                phase = self.state['phases'][index]
                if every:
                    progress.setLabelText(tr("Medindo a fase {name}…", name=phases.phase_title(phase)))
                self.results.pop(index, None)
                self.results[index] = phases.measure(self.volume, self.images, self.state, phase, on_progress)
                self.unit = self.results[index].unit
        except PoresCancelled:
            pass        # As fases que já terminaram ficam
        except MemoryError:
            QMessageBox.warning(self, tr("Medir objetos"), tr("Faltou memória. Recorte ou reduza as fotos."))
        finally:
            progress.close()
        self.selected = None
        self.show_result()
        if every and len(self.results) > 1:
            self.tabs.setCurrentIndex(4)

    def set_ignored(self, ignore):
        numbers = {self.table_model.number(index.row()) for index in self.table.selectionModel().selectedRows()}
        if not numbers:
            return
        self.result.ignore(self.ignored | numbers if ignore else self.ignored - numbers)
        self.table_model.ignored = self.ignored
        self.phase['ignored'] = [phases.anchor(self.images, self.analysis, number) for number in sorted(self.ignored)]
        self.table.viewport().update()
        self.show_results()
        self.show_layer()

    # O que aparece

    def show_results(self):
        """Textos do painel, da confiabilidade e do gráfico."""
        n = len(self.state['regions'])
        self.clearRegionsButton.setVisible(n > 0)
        self.clearRegionsButton.setText(tr("Apagar a região marcada") if n == 1 else
                                        tr("Apagar as {n} regiões marcadas", n=n))
        problem, missing = self.problem(), self.missing()
        self.missingBox.setVisible(bool(missing))
        for key, widget in (('gray', self.grayButton), ('pixel', self.pixelBox),
                            ('heights', self.heightsButton), ('unit', self.heightUnitBox)):
            widget.setVisible(key in missing)
        self.noteLabel.setText(problem)
        self.noteLabel.setVisible(bool(problem))
        done = self.summary is not None
        self.intervalNote.setVisible(done and self.summary['interval'] is not None)
        for widget in (self.exportButton, self.ignoreButton, self.restoreButton):
            widget.setEnabled(done and len(self.analysis) > 0)
        if not done:
            self.show_connections()
            self.show_phases()
            self.resultLabel.setText(tr("Clique em Medir. Só a parte dentro dos cortes da área Volume é medida."))
            self.reliabilityLabel.setText(tr("Aparece aqui depois da medição."))
            self.chart.set_values(np.zeros(0), self.unit)
            return
        self.resultLabel.setText("<br>".join(f"{title}: <b>{value}</b>" for title, value in self.summary_lines()))
        self.reliabilityLabel.setText(self.reliability_text())
        keep = np.ones(len(self.analysis), bool)
        keep[[number - 1 for number in self.ignored]] = False
        self.chart.set_values(self.analysis.pores['diameter'][keep], self.unit)
        self.show_connections()
        self.show_phases()

    def show_connections(self):
        """A aba Ligações. Sem separar os objetos, ainda dá para dizer se algum atravessa a amostra."""
        split = self.analysis is not None and bool(self.analysis.settings.split)
        self.contact_model.set_contacts(self.analysis.contacts if split else None, self.unit, self.ignored)
        self.contactTable.setVisible(split)
        if self.analysis is None or not self.summary['count']:
            self.connectionLabel.setText(tr("Aparece aqui depois da medição."))
            return
        c = connection(self.analysis, self.ignored)
        axes = [name for name, crosses in zip(("X", "Y", "Z"), c['spans']) if crosses]
        lines = []
        if split:
            lines.append(tr("Ligações entre objetos encostados: {n}. Cada objeto encosta, em média, em {mean} outros.",
                            n=c['contacts'], mean=short(c['neighbours'])))
            if c['contacts']:
                lines.append(tr("Ligação mediana: pescoço de {width} {unit} e área de {area} {unit}².",
                                width=short(c['width']), area=short(c['area']), unit=self.unit))
        else:
            lines.append(tr("Marque Separar objetos encostados para medir a ligação entre eles."))
        lines.append(tr("Redes de objetos que se tocam: {n}. A maior tem {share} do volume da fase.",
                        n=c['networks'], share=percent(c['largest'])))
        lines.append(tr("Há uma rede que atravessa a região medida de um lado ao outro em {axes}.", axes=", ".join(axes))
                     if axes else tr("Nenhuma rede atravessa a região medida de um lado ao outro."))
        self.connectionLabel.setText("<br>".join(lines))

    def phase_rows(self):
        """[(fase, resultado ou None)] na ordem da lista."""
        return [(phase, self.results.get(k)) for k, phase in enumerate(self.state['phases'])]

    def show_phases(self):
        """A aba Fases: as medidas lado a lado, e quanto dos tons ficou sem fase ou em duas."""
        rows = self.phase_rows()
        self.phaseTable.setRowCount(len(rows))
        for k, (phase, result) in enumerate(rows):
            values = [phases.phase_title(phase), phases.tone_text(phase, self.volume.threshold_spin.value())]
            if result is None:
                values += ["–"] * 5
            else:
                s, r = result.summary, reliability(result.analysis, result.summary, result.ignored)
                values += [percent(s['porosity']), self.interval_text(s) if s['interval'] else "–", str(s['count']),
                           f"{short(s['median_diameter'])} {self.unit}", tr(LEVEL_NAMES[r['porosity']])]
            for column, value in enumerate(values):
                self.phaseTable.setItem(k, column, QTableWidgetItem(value))
        measured = [result for _, result in rows if result]
        self.phaseNote.setVisible(len(measured) > 1)
        if len(measured) > 1:
            free, shared = phases.tones_shared(measured)
            notes = [tr("Tons sem nenhuma das fases medidas: {share} do volume analisado.", share=percent(free))]
            if shared:
                notes.append(tr("<b>Tons em mais de uma fase: {share}.</b> Eles são contados em todas elas.",
                                share=percent(shared)))
            self.phaseNote.setText(" ".join(notes))

    def names(self):
        """(nome do que é medido em títulos, porosidade ou fração)"""
        return phases.phase_title(self.phase), phases.fraction_title(self.phase)

    @staticmethod
    def interval_text(summary):
        return tr("{low} a {high}", low=percent(summary['interval'][0]), high=percent(summary['interval'][1]))

    def summary_lines(self):
        """[(título, valor)] do resumo, para a tela."""
        s, unit = self.summary, self.unit
        objects, fraction = self.names()
        lines = [(fraction, percent(s['porosity']))]
        if s['interval']:
            lines.append((tr("Intervalo de 95 %"), self.interval_text(s)))
        lines += [(objects, str(s['count'])),
                  (tr("Diâmetro mediano"), f"{short(s['median_diameter'])} {unit}"),
                  (tr("Maior diâmetro"), f"{short(s['largest_diameter'])} {unit}"),
                  (tr("Volume analisado"), f"{short(s['analysed_volume'])} {unit}³"),
                  (tr("Fora da análise"), percent(s['excluded'])),
                  (tr("Descartado como ruído"), percent(s['noise']))]
        own = self.own_count()
        if own:
            lines.append((tr("Fotos com limiar próprio"), str(own)))
        if self.analysis.marks:
            lines.append((tr("Indentações reconhecidas"), str(self.count_marks())))
        return lines

    def own_count(self):
        """Quantas das fotos medidas tinham limiar próprio."""
        settings = self.analysis.settings
        return 0 if settings.band else len(set(settings.own) & set(self.analysis.layers.tolist()))

    def count_marks(self):
        """A mesma indentação aparece em várias fotos: conta os lugares."""
        places = []
        for corners in self.analysis.marks:
            centre, size = corners.mean(axis=0), np.ptp(corners, axis=0).max()
            if all(np.hypot(*(centre - other)) > size / 2 for other in places):
                places.append(centre)
        return len(places)

    def reliability_text(self):
        r, unit = reliability(self.analysis, self.summary, self.ignored), self.unit
        fraction = self.names()[1]
        if not r['count']:
            return tr("Nada foi encontrado com este limiar.")

        def paragraph(title, level, sentences):
            return (f'<p><span style="color:{LEVEL_COLORS[level]}">●</span> <b>{title}: {tr(LEVEL_NAMES[level])}</b><br>'
                    + " ".join(s for s in sentences if s) + "</p>")

        low, high = r['threshold_range']
        interval, own = self.summary['interval'], self.own_count()
        sentences = [
            tr("O intervalo de 95 %, de {low} a {high}, é a faixa onde o valor real deve estar, se o resto do material for "
               "como esta região: medindo muitas regiões parecidas, cerca de 95 em cada 100 faixas feitas assim conteriam "
               "o valor real. Ele vem da diferença entre 16 blocos da área analisada e não inclui o erro de um limiar "
               "mal escolhido.", low=percent(interval[0]), high=percent(interval[1]))
            if interval else tr("A área é pequena demais para estimar a variação."),
            (tr("Com a faixa 10 tons mais estreita ou mais larga em cada lado, a fração iria de {low} a {high}.",
                low=percent(low), high=percent(high)) if self.analysis.settings.band else
             tr("Com o limiar 10 tons abaixo ou acima, a fração iria de {low} a {high}.",
                low=percent(low), high=percent(high)))]
        if own:
            sentences.append((tr("1 foto usa um limiar próprio.") if own == 1 else
                              tr("{n} fotos usam um limiar próprio.", n=own))
                             + " " + tr("A tabela de camadas diz qual. Ao publicar o número, diga por quê."))
        if r['height'] < r['width']:
            sentences.append(tr(
                "As camadas somam {height} {unit} de altura, menos que a largura típica de um objeto, {width} {unit}. "
                "O número vale para esta região, quase como uma foto só, e não para a peça inteira.",
                height=short(r['height']), width=short(r['width']), unit=unit))
        text = paragraph(fraction, r['porosity'], sentences)

        text += paragraph(tr("Volume de cada objeto"), r['volume'], [
            tr("{whole} de {count} estão inteiros e ocupam {n} fatias ou mais, com erro de até 8 %.",
               whole=r['whole'], count=r['count'], n=WHOLE_SLICES),
            tr("{cut} foram cortados pela borda do volume: o volume deles é um mínimo.", cut=r['cut']) if r['cut'] else "",
            tr("{single} ocupam uma fatia só: não há como saber a altura deles.", single=r['single'])
            if r['single'] else ""])
        text += paragraph(tr("Forma e orientação"), r['shape'], [
            tr("{shaped} de {count} estão inteiros e ocupam {n} fatias ou mais, o mínimo para falar de forma.",
               shaped=r['shaped'], count=r['count'], n=SHAPE_SLICES)])
        if GOOD != r['shape']:
            text += "<p>" + tr(
                "Para a próxima amostra: um objeto típico daqui tem {width} {unit} de largura. Fotos a cada {step} {unit} "
                "ou menos dariam {n} fatias a ele. A camada mais grossa hoje tem {thickest} {unit}.",
                width=short(r['width']), step=short(r['step']), n=SHAPE_SLICES,
                thickest=short(r['thickest']), unit=unit) + "</p>"
        return text

    def show_layer(self, *_):
        """Foto da camada com os poros medidos ou, antes de medir, com o que o limiar pega."""
        self.show_threshold()
        if self.photos is None or not self.volume.manager.is_grayscale or not len(self.photos):
            self.layerLabel.setText("")
            return
        layer = min(self.layerSlider.value(), len(self.photos) - 1)
        names = self.images.names()
        # Com o nome: é por ele que a lista de limiares próprios e as tabelas chamam a foto
        name = Path(names[layer]).stem if layer < len(names) else ""
        self.layerLabel.setText(tr("Camada {n} de {total}", n=layer + 1, total=len(self.photos))
                                + (f" ({name if len(name) <= 16 else name[:15] + '…'})" if name else ""))
        self.layerLabel.setToolTip(names[layer] if layer < len(names) else "")
        photo = self.photos[layer]
        self.view.set_photo(photo)
        if not self.paintCheck.isChecked():
            self.view.set_overlay(None)
            return

        def color(rgb, alpha):
            return (alpha << 24) | (rgb[0] << 16) | (rgb[1] << 8) | rgb[2]

        if self.analysis is None:
            threshold = self.thresholdSpin.value()
            mask = phases.phase_settings(self.phase, threshold).pick(photo, threshold)
            colors = np.where(mask, np.uint32(color(PORE, 150)), np.uint32(0))
            for x0, y0, x1, y1 in self.regions():
                colors[max(0, y0):max(0, y1), max(0, x0):max(0, x1)] = color(EXCLUDED, 110)
            self.view.set_overlay(colors)
            return
        _, (y0, _), (x0, _) = self.analysis.box
        found = np.flatnonzero(self.analysis.layers == layer)
        if not len(found):      # Fora dos cortes, ou sem espessura
            self.view.set_overlay(None)
            return
        i = int(found[0])
        palette = np.full(len(self.analysis) + 1, color(PORE, 170), np.uint32)
        if self.analysis.settings.split and len(self.analysis):
            if self.result.colors is None:
                self.result.colors = neighbour_colors(self.analysis)
            red, green, blue = SEPARATED[self.result.colors].astype(np.uint32).T
            palette[1:] = np.uint32(170 << 24) | red << 16 | green << 8 | blue
        palette[0] = 0
        palette[list(self.ignored)] = color(IGNORED, 170)
        if self.selected:
            palette[self.selected] = color(SELECTED, 230)
        colors = palette[self.analysis.labels(i)]
        if self.analysis.excluded[i] is not None:
            colors[self.analysis.excluded[i]] = color(EXCLUDED, 110)
        self.view.set_overlay(colors, x0, y0)

    def pick(self, x, y):
        """Clique na foto: escolhe o poro na tabela."""
        if self.analysis is None:
            return
        _, (y0, _), (x0, _) = self.analysis.box
        found = np.flatnonzero(self.analysis.layers == self.layerSlider.value())
        number = self.result.number_at(int(found[0]), x - x0, y - y0) if len(found) else 0
        if number:
            self.tabs.setCurrentIndex(1)
            index = self.table_model.index(self.table_model.row_of(number), 0)
            self.table.selectionModel().setCurrentIndex(
                index, QItemSelectionModel.ClearAndSelect | QItemSelectionModel.Rows)
            self.table.scrollTo(index)

    def on_row_changed(self, index, _):
        """Linha da tabela: vai à camada do poro e o destaca."""
        if self.analysis is None or not index.isValid():
            return
        self.selected = number = self.table_model.number(index.row())
        pores = self.analysis.pores
        first, count = pores['first'][number - 1], pores['layers'][number - 1]
        inside = self.analysis.layers[first:first + count].tolist()
        if self.layerSlider.value() not in inside:
            self.layerSlider.setValue(inside[len(inside) // 2])
        self.show_layer()
        if not self.view.fitted:
            _, (y0, _), (x0, _) = self.analysis.box
            dx, dy = self.analysis.pixel
            self.view.centerOn(pores['x'][number - 1] / dx + x0, pores['y'][number - 1] / dy + y0)

    # Exportação

    def ask_path(self, title, suffix, filters):
        folder = self.images.selected_dir
        name = f"{Path(folder).name if folder else 'rec3d'}_{suffix}"
        path, _ = QFileDialog.getSaveFileName(self, title, name, filters)
        return Path(path) if path else None

    def save(self, write):
        """Executa a gravação com o cursor de espera. Retorna True se deu certo."""
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            write()
        except ExportError as error:
            message = str(error)
        except PermissionError:
            message = tr("O arquivo não pôde ser gravado. Ele está aberto em outro programa?")
        except (OSError, MemoryError) as error:
            message = tr("O arquivo não pôde ser gravado: {error}", error=error)
        else:
            message = None
        finally:
            QApplication.restoreOverrideCursor()
        if message:
            QMessageBox.critical(self, tr("Exportar"), message)
        return message is None

    def export_tables(self):
        path = self.ask_path(tr("Exportar tabelas"), "objetos.csv", "CSV (*.csv)")
        if path is None:
            return
        path = path.with_suffix('.csv')
        stem = path.stem
        others = {'layers': path.with_name(f"{stem}_{tr('camadas')}.csv"),
                  'summary': path.with_name(f"{stem}_{tr('resumo')}.csv")}
        if self.analysis.settings.split:
            others['contacts'] = path.with_name(f"{stem}_{tr('ligacoes')}.csv")
        if len(self.results) > 1:
            others['phases'] = path.with_name(f"{stem}_{tr('fases')}.csv")
        existing = [p.name for p in others.values() if p.exists()]
        if existing and QMessageBox.question(
                self, tr("Exportar tabelas"),
                tr("Estes arquivos já existem: {names}. Substituir?", names=", ".join(existing))) != QMessageBox.Yes:
            return
        if self.save(lambda: self.write_tables(
                path, others['layers'], others['summary'], others.get('contacts'), others.get('phases'))):
            QMessageBox.information(self, tr("Exportar tabelas"), tr(
                "Tabelas gravadas: {names}.", names=", ".join(p.name for p in (path, *others.values()))))

    def write_tables(self, pores_path, layers_path, summary_path, contacts=None, phases_path=None):
        decimal, unit = i18n.decimal(), self.unit
        pores, s = self.analysis.pores, self.summary
        columns = pore_columns(unit)
        rows = []
        for i in range(len(self.analysis)):
            error = None if pores['cut'][i] else pore_error(pores['slices'][i])
            rows.append([i + 1, *(None if key == 'tilt' and pores['layers'][i] < 2 else pores[key][i]
                                  for _, key, _ in columns),
                         int(pores['voxels'][i]), tr("sim") if pores['cut'][i] else tr("não"),
                         None if error is None else 100 * error,
                         tr("sim") if i + 1 in self.ignored else tr("não")])
        write_table(pores_path, [tr("Nº"), *(title for title, _, _ in columns), tr("Tamanho (px)"),
                                 tr("Cortado pela borda"), tr("Erro esperado no volume (%)"), tr("Ignorado")],
                    rows, decimal)

        if contacts:
            table = self.contact_model
            write_table(contacts, [title for title, _ in table.titles], [
                [*(int(table.columns[key][i]) for key in 'ab'), float(table.columns['width'][i]),
                 float(table.columns['area'][i]), 100 * float(table.columns['ratio'][i])] for i in np.sort(table.order)], decimal)
        if phases_path:
            write_table(phases_path, [
                tr("Fase"), tr("Tons"), tr("Fração em volume (%)"), tr("Limite inferior do intervalo de 95 %"),
                tr("Limite superior do intervalo de 95 %"), tr("Objetos"), tr("Diâmetro mediano ({unit})", unit=unit)], [
                [phases.phase_title(phase), phases.tone_text(phase, self.volume.threshold_spin.value()),
                 100 * r.summary['porosity'], *(100 * v if v is not None else None for v in r.summary['interval'] or (None, None)),
                 r.summary['count'], r.summary['median_diameter']] for phase, r in self.phase_rows() if r], decimal)

        objects, fraction = self.names()
        names, settings = self.images.names(), self.analysis.settings
        top = np.cumsum(self.analysis.thickness) - self.analysis.thickness
        write_table(layers_path, [
            tr("Imagem"), tr("Início em Z ({unit})", unit=unit), tr("Espessura ({unit})", unit=unit),
            tr("Área analisada ({unit}²)", unit=unit), tr("Fração em área (%)"), objects, tr("Limiar"),
            tr("Limiar próprio")],
            [[names[layer], top[i], self.analysis.thickness[i], s['layer_area'][i], 100 * s['layer_fraction'][i],
              int(s['layer_count'][i]), None if settings.band else int(settings.threshold_of(layer)),
              tr("sim") if int(layer) in settings.own and not settings.band else tr("não")] for i, layer in enumerate(self.analysis.layers)], decimal)

        interval = s['interval'] or (None, None)
        r, c = reliability(self.analysis, s, self.ignored), connection(self.analysis, self.ignored)
        levels = {key: tr(LEVEL_NAMES[r[key]]) if r['count'] else "" for key in ('porosity', 'volume', 'shape')}
        write_table(summary_path, [tr("Medida"), tr("Valor"), tr("Unidade")], [
            [fraction, 100 * s['porosity'], "%"],
            [tr("Limite inferior do intervalo de 95 %"), interval[0] and 100 * interval[0], "%"],
            [tr("Limite superior do intervalo de 95 %"), interval[1] and 100 * interval[1], "%"],
            [objects, s['count'], ""],
            [tr("Objetos por volume"), s['density'], f"1/{unit}³"],
            [tr("Volume médio"), s['mean_volume'], f"{unit}³"],
            [tr("Diâmetro mediano"), s['median_diameter'], unit],
            [tr("Maior diâmetro"), s['largest_diameter'], unit],
            [tr("Volume analisado"), s['analysed_volume'], f"{unit}³"],
            [tr("Fora da análise"), 100 * s['excluded'], "%"],
            [tr("Descartado como ruído"), 100 * s['noise'], "%"],
            [tr("Objetos ignorados"), len(self.ignored), ""],
            [tr("Cortados pela borda"), r['cut'], ""],
            [tr("Em uma fatia só"), r['single'], ""],
            [tr("Confiança: {name}", name=fraction), levels['porosity'], ""],
            [tr("Confiança: volume de cada objeto"), levels['volume'], ""],
            [tr("Confiança: forma e orientação"), levels['shape'], ""],
            [tr("Fase"), objects, ""],
            [tr("Tons medidos"), phases.tone_text(self.phase, settings.threshold), tr("tom de cinza")],
            [tr("Fotos com limiar próprio"), self.own_count(), ""],
            [tr("Menor tamanho"), settings.min_voxels, "px"],
            [tr("Pescoço que separa os objetos"), 100 * settings.split if settings.split else tr("não separa"),
             "%" if settings.split else ""],
            *([[tr("Ligações entre objetos"), c['contacts'], ""],
               [tr("Largura mediana das ligações"), c['width'], unit],
               [tr("Área mediana das ligações"), c['area'], f"{unit}²"]] if settings.split else []),
            [tr("Redes de objetos que se tocam"), c['networks'], ""],
            [tr("Volume na maior rede"), 100 * c['largest'], "%"],
            [tr("Uma rede atravessa em"), ", ".join(n for n, v in zip("XYZ", c['spans']) if v) or tr("nenhuma direção"), ""],
            [tr("Indentações reconhecidas"), self.count_marks(), ""],
            [tr("Regiões excluídas à mão"), len(settings.regions), ""],
            [tr("Largura do pixel"), self.analysis.pixel[0], unit],
            [tr("Altura do pixel"), self.analysis.pixel[1], unit],
        ], decimal)

    def label_step(self):
        """Passo do mapa: a camada mais fina, para que nenhuma suma, sem passar de 1000 páginas."""
        thickness = self.analysis.thickness
        return max(thickness.min(), thickness.sum() / 1000)

    def export_labels(self):
        path = self.ask_path(tr("Exportar mapa dos objetos"), "mapa.tif", "TIFF (*.tif)")
        if path is None:
            return
        analysis = self.analysis
        centres, step, _ = uniform_slices(analysis.thickness, self.label_step())
        dtype = np.uint16 if len(analysis) < 2 ** 16 else np.int32
        self.save(lambda: write_tiff(
            path.with_suffix('.tif'), label_pages(analysis, self.label_step(), self.ignored), len(centres),
            analysis.shape, dtype, analysis.pixel, step, self.unit))

    def export_mesh(self):
        path = self.ask_path(tr("Exportar malha dos objetos"), "objetos.stl", "STL (*.stl);;PLY (*.ply)")
        if path is None:
            return
        if path.suffix.lower() not in ('.stl', '.ply'):
            path = path.with_name(path.name + '.stl')
        used = []

        def write():
            made = pore_mesh(self.analysis, self.ignored, max_faces=MAX_FACES)
            if made is None:
                raise ExportError(tr("Não há objetos para exportar."))
            used.append(made[1])
            write_mesh(path, made[0])

        if self.save(write) and used[0] > 1:
            QMessageBox.information(self, tr("Exportar"), tr(
                "A malha foi feita com 1 ponto a cada {n} px, para não passar de 1 milhão de faces.", n=used[0]))

    # Janela

    def changeEvent(self, event):
        super().changeEvent(event)
        if self.volume is not None and event.type() == QEvent.ActivationChange and self.isActiveWindow() and self.isVisible():
            self.load_photos()      # As fotos podem ter mudado na janela principal

    def closeEvent(self, event):
        if self.volume is not None:
            self.volume.threshold_spin.valueChanged.disconnect(self.sync_threshold)
            self.volume.histogram.released.disconnect(self.sync_threshold)
            # A janela fechada não segura as fotos na memória; a próxima é criada do zero
            self.volume = self.photos = None
            self.results = {}
            self.table_model.set_analysis(None, self.unit, set())
        super().closeEvent(event)
