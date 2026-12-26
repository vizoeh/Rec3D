"""Janela que mede cada poro, mostra onde ele está nas fotos e diz quanto confiar nos números."""
from pathlib import Path

import numpy as np
from PySide6.QtCore import QAbstractTableModel, QEvent, QItemSelectionModel, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QFileDialog, QFrame,
                               QGraphicsScene, QGraphicsView, QHBoxLayout, QHeaderView, QLabel, QMenu, QMessageBox,
                               QProgressDialog, QPushButton, QScrollArea, QSlider, QSpinBox, QSplitter, QTableView,
                               QTabWidget, QToolButton, QVBoxLayout, QWidget)

import i18n
import theme
from exporting import (ExportError, label_pages, pore_mesh, uniform_slices, write_mesh, write_table, write_tiff)
from i18n import mark, tr
from images_area import number
from panel import NumberSpin, PanelMixin
from photo_view import SCALE
from pores import (CAUTION, GOOD, POOR, SHAPE_SLICES, WHOLE_SLICES, PoresCancelled, Settings, analyse, pore_error,
                   reliability)
from scale import METERS

PORE = (224, 62, 82)            # Poro contado
IGNORED = (128, 128, 128)       # Poro que o usuário mandou ignorar
SELECTED = (255, 183, 27)       # O âmbar do programa
EXCLUDED = (40, 110, 200)       # Fora da análise
LEVEL_NAMES = {GOOD: mark("Confiável"), CAUTION: mark("Use com cuidado"), POOR: mark("Não confiável")}
LEVEL_COLORS = {GOOD: '#2e8b57', CAUTION: '#d08a00', POOR: '#c0392b'}
DEFAULTS = {'bright': False, 'min_voxels': 20, 'skip_marks': True, 'skip_outside': True, 'regions': [], 'ignored': []}
MAX_FACES = 1_000_000


def short(value):
    """Número com 3 algarismos significativos: mais do que isso as fotos não sustentam."""
    return number(value, max(0, 2 - int(np.floor(np.log10(abs(value)))))) if value else "0"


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
        (tr("Volume ({unit}³)", unit=unit), 'volume', tr("Soma de área × espessura das fatias do poro")),
        (tr("Diâmetro equivalente ({unit})", unit=unit), 'diameter', tr("Diâmetro da esfera de mesmo volume")),
        (tr("Camadas"), 'layers', tr("Em quantas fotos o poro aparece")),
        (tr("Maior área ({unit}²)", unit=unit), 'max_area', tr("Área do poro na foto em que ele é maior")),
        (tr("Eixo maior ({unit})", unit=unit), 'major', tr("Eixos do elipsoide de mesmo volume e inércia")),
        (tr("Eixo médio ({unit})", unit=unit), 'middle', tr("Eixos do elipsoide de mesmo volume e inércia")),
        (tr("Eixo menor ({unit})", unit=unit), 'minor', tr("Eixos do elipsoide de mesmo volume e inércia")),
        (tr("Inclinação (°)"), 'tilt', tr("Ângulo do eixo maior com o plano das fotos: 0 deitado, 90 em pé")),
        (tr("X ({unit})", unit=unit), 'x', tr("Centro do poro na área analisada")),
        (tr("Y ({unit})", unit=unit), 'y', tr("Centro do poro na área analisada")),
        (tr("Z ({unit})", unit=unit), 'z', tr("Centro do poro, a partir da primeira camada analisada")),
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
            return tr("Nº") if role == Qt.DisplayRole else tr("O mesmo número do mapa de poros exportado")
        if section == 1:
            return tr("Situação") if role == Qt.DisplayRole else tr(
                "Quanto se sabe sobre o volume. O erro é o da amostragem de um poro elipsoidal pelas fatias.")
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
        return int(pores[key][i]) if key == 'layers' else short(float(pores[key][i]))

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
        self.counts = np.zeros(0)
        if len(diameters):
            low, high = float(diameters.min()), float(diameters.max())
            bins = int(np.clip(np.ceil(np.log2(len(diameters))) + 1, 1, 14)) if high > low * 1.001 else 1
            self.edges = np.geomspace(low, high, bins + 1) if bins > 1 else np.array([low, high])
            self.counts = np.histogram(diameters, self.edges)[0] if bins > 1 else np.array([len(diameters)])
        self.update()

    def paintEvent(self, _):
        painter = QPainter(self)
        painter.setPen(QColor(theme.current.text))
        line = painter.fontMetrics().height()
        if not len(self.counts):
            painter.drawText(self.rect(), Qt.AlignCenter, tr("Nenhum poro para mostrar"))
            return
        area = QRectF(self.rect()).adjusted(theme.px(24), 2 * line, -theme.px(24), -2.4 * line)
        painter.drawText(QRectF(0, 0, self.width(), 1.5 * line), Qt.AlignCenter, tr("Número de poros por tamanho"))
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
    volume: o VolumeWidget, de onde vêm as fotos, o limiar, os cortes e a escala.
    images: a ImagesArea, que sabe o nome de cada foto e como ela foi recortada ou alinhada.
    state: dict guardado no projeto (ver DEFAULTS); é alterado aqui.
    refresh: função que leva ao volume o que mudou nas fotos.
    """

    volume = None       # O Qt avisa mudanças da janela antes de __init__ terminar

    def __init__(self, volume, images, state, refresh, parent=None):
        super().__init__(parent, Qt.Window)
        self.setWindowTitle(tr("Medir poros"))
        self.volume, self.images, self.state, self.refresh = volume, images, state, refresh
        self.analysis, self.summary, self.unit = None, None, "px"
        self.ignored, self.selected, self.photos, self.geometry = set(), None, None, None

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
        self.phaseCombo = QComboBox()
        self.phaseCombo.addItem(tr("Escuro: poros e trincas"), False)
        self.phaseCombo.addItem(tr("Claro: partículas"), True)
        self.phaseCombo.setCurrentIndex(int(self.state['bright']))
        # Sem isto, o texto mais longo não deixaria espaço para o botão
        self.phaseCombo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.phaseCombo.setMinimumContentsLength(10)
        row = QHBoxLayout()
        row.addWidget(self.phaseCombo, stretch=1)
        row.addWidget(self._button(
            tr("Inverter"), lambda: self.phaseCombo.setCurrentIndex(1 - self.phaseCombo.currentIndex()),
            tr("Troca entre medir o que é mais escuro e o que é mais claro que o limiar. As fotos não mudam.")))
        section.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(QLabel(tr("Limiar")))
        self.thresholdSlider = QSlider(Qt.Horizontal)
        self.thresholdSpin = QSpinBox()
        for widget in (self.thresholdSlider, self.thresholdSpin):
            widget.setRange(0, 255)
            widget.setValue(self.volume.threshold_spin.value())
        self.thresholdSpin.setKeyboardTracking(False)
        self.thresholdSpin.setToolTip(tr("Tom de cinza que separa poro de material. É o mesmo da área Volume."))
        row.addWidget(self.thresholdSlider, stretch=1)
        row.addWidget(self.thresholdSpin)
        section.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(QLabel(tr("Menor tamanho")), stretch=1)
        self.minimumSpin = QSpinBox()
        self.minimumSpin.setRange(1, 1_000_000)
        self.minimumSpin.setValue(self.state['min_voxels'])
        self.minimumSpin.setSuffix(" px")
        self.minimumSpin.setToolTip(tr("Total de px somando as fotos em que o poro aparece. Abaixo disso, conta como ruído."))
        row.addWidget(self.minimumSpin)
        section.addLayout(row)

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
        self.noteLabel = self._text(section, 'warning')

        section = self._section(column, tr("Resultado"))
        self.resultLabel = self._text(section)
        self.exportButton = QToolButton()
        self.exportButton.setText(tr("Exportar"))
        self.exportButton.setPopupMode(QToolButton.InstantPopup)
        menu = QMenu(self.exportButton)
        menu.addAction(tr("Tabelas (CSV)…"), self.export_tables)
        menu.addAction(tr("Mapa dos poros (TIFF)…"), self.export_labels)
        menu.addAction(tr("Malha 3D dos poros (STL, PLY)…"), self.export_mesh)
        self.exportButton.setMenu(menu)
        section.addWidget(self.exportButton)
        column.addStretch()

        self.phaseCombo.currentIndexChanged.connect(self.on_setting_changed)
        self.minimumSpin.valueChanged.connect(self.on_setting_changed)
        self.marksCheck.toggled.connect(self.on_setting_changed)
        self.outsideCheck.toggled.connect(self.on_setting_changed)
        self.thresholdSlider.valueChanged.connect(self.thresholdSpin.setValue)
        self.thresholdSpin.valueChanged.connect(self.volume.threshold_spin.setValue)
        self.regionButton.toggled.connect(lambda on: self.view.set_drawing(on))
        self.clearRegionsButton.clicked.connect(self.clear_regions)
        self.measureButton.clicked.connect(self.measure_or_explain)

        scroll = QScrollArea()
        scroll.setObjectName('panel')
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setFixedWidth(theme.px(312))
        scroll.setWidget(page)
        self.panel = scroll
        return scroll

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
        self.paintCheck = QCheckBox(tr("Pintar poros"))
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
        self.ignoreButton.setToolTip(tr("Não é poro? Ele sai da conta, e o lugar dele também sai do volume analisado."))
        self.ignoreButton.clicked.connect(lambda: self.set_ignored(True))
        self.restoreButton = QPushButton(tr("Voltar a contar"))
        self.restoreButton.clicked.connect(lambda: self.set_ignored(False))
        row.addWidget(self.ignoreButton)
        row.addWidget(self.restoreButton)
        row.addStretch()
        layout.addLayout(row)
        tabs.addTab(page, tr("Poros"))

        self.chart = SizeChart()
        tabs.addTab(self.chart, tr("Tamanhos"))
        self.tabs = tabs
        return tabs

    # Fotos e regiões. As posições são guardadas em px da foto original, como as medidas da
    # área Imagens: assim continuam no lugar depois de recortar, alinhar ou reduzir.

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
        texts = {'pixel': tr("o tamanho do pixel"), 'heights': tr("as alturas das fotos"),
                 'unit': tr("a unidade das alturas")}
        names = [text for key, text in texts.items() if key in missing]
        rest = tr("Para calcular volumes, falta: {items}. Complete no alto deste painel.",
                  items=", ".join(names)) if names else ""
        return " ".join(text for text in (color, rest) if text)

    def missing(self):
        """O que falta: 'gray', 'pixel', 'heights' (valores) e 'unit' (unidade delas)."""
        if self.photos is None:
            return set()
        found = set() if self.volume.manager.is_grayscale else {'gray'}
        if self.volume.real_geometry() is None:
            scale = self.volume.scale_manager
            if scale.unit_x not in METERS or scale.unit_y not in METERS:
                found.add('pixel')
            if not self.images.unitCombo.currentData():
                found.add('unit')
            if not self.images.height_step()[1] and (
                    'unit' not in found or all(v is None for v in self.images.height_values())):
                found.add('heights')
        return found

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

    def matrix(self, index=0):
        """Leva a foto original à atual."""
        return self.images.frame(self.images.names()[index])

    def regions(self):
        """Regiões excluídas em px das fotos atuais."""
        boxes = []
        for x0, y0, x1, y1 in self.state['regions']:
            corners = self.matrix() @ np.array([(x, y, 1) for x in (x0, x1) for y in (y0, y1)], float).T
            (left, right), (top, bottom) = ((c.min(), c.max()) for c in corners[:2] / corners[2])
            boxes.append((round(left), round(top), round(right), round(bottom)))
        return boxes

    def add_region(self, area):
        inverse = np.linalg.inv(self.matrix())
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

    def settings(self):
        return Settings(
            threshold=self.thresholdSpin.value(), bright=self.phaseCombo.currentData(),
            min_voxels=self.minimumSpin.value(), skip_marks=self.marksCheck.isChecked(),
            skip_outside=self.outsideCheck.isChecked(), regions=self.regions())

    def on_setting_changed(self):
        self.state.update(bright=self.phaseCombo.currentData(), min_voxels=self.minimumSpin.value(),
                          skip_marks=self.marksCheck.isChecked(), skip_outside=self.outsideCheck.isChecked())
        self.clear_analysis()
        self.show_layer()

    def sync_threshold(self, *_):
        """O limiar mudou, aqui ou na área Volume."""
        value = self.volume.threshold_spin.value()
        for widget in (self.thresholdSlider, self.thresholdSpin):
            widget.blockSignals(True)
            widget.setValue(value)
            widget.blockSignals(False)
        self.clear_analysis()
        self.show_layer()

    def clear_analysis(self):
        self.analysis, self.summary, self.selected = None, None, None
        self.ignored = set()
        self.table_model.set_analysis(None, self.unit, self.ignored)
        self.show_results()

    def measure_or_explain(self):
        """O botão Medir. Se ainda falta algo, diz o quê: clicar nunca fica sem resposta."""
        self.fill_missing()
        try:
            self.measure()
        except Exception as error:
            print(f"Erro ao medir os poros: {error!r}")
            QMessageBox.critical(self, tr("Medir poros"), tr("Não foi possível medir:\n{error}", error=error))
            return
        problem = self.problem()
        if problem:
            self.panel.ensureWidgetVisible(self.missingBox)
            QMessageBox.information(self, tr("Medir poros"), problem)

    def measure(self):
        self.load_photos()
        if self.problem():
            self.show_results()
            return
        dx, dy, thickness, unit = self.volume.real_geometry()
        height = float(np.sum(thickness))
        low, high = self.volume.cut_ranges['z']
        _, rows, columns = self.volume.get_cut_box()
        box = ((low / 100 * height, max(high, low + 0.01) / 100 * height), rows, columns)

        progress = QProgressDialog(tr("Medindo os poros…"), tr("Cancelar"), 0, 0, self)
        progress.setWindowModality(Qt.WindowModal)
        progress.setMinimumDuration(400)

        def on_progress(done, total):
            progress.setMaximum(total)
            progress.setValue(done)
            QApplication.processEvents()
            return not progress.wasCanceled()

        try:
            analysis = analyse(self.photos, thickness, (dx, dy), self.settings(), box, on_progress)
        except PoresCancelled:
            return
        except MemoryError:
            QMessageBox.warning(self, tr("Medir poros"), tr("Faltou memória. Recorte ou reduza as fotos."))
            return
        finally:
            progress.close()
        self.analysis, self.unit = analysis, unit
        self.ignored = self.find_ignored()
        self.table_model.set_analysis(analysis, unit, self.ignored)
        self.table.horizontalHeader().setSortIndicator(0, Qt.AscendingOrder)
        self.table.resizeColumnsToContents()
        self.update_summary()
        self.show_layer()

    def find_ignored(self):
        """Poros que hoje ocupam os pontos que o usuário mandou ignorar."""
        names, found = self.images.names(), set()
        _, (y0, _), (x0, _) = self.analysis.box
        layers = self.analysis.layers.tolist()
        for name, x, y in self.state['ignored']:
            if name in names and names.index(name) in layers:
                index = names.index(name)
                px, py, scale = self.matrix(index) @ (x, y, 1)
                number = self.number_at(layers.index(index), int(px / scale) - x0, int(py / scale) - y0)
                if number:
                    found.add(number)
        return found

    def number_at(self, i, x, y):
        """Número do poro naquele px da área analisada, ou 0."""
        h, w = self.analysis.shape
        if not (0 <= x < w and 0 <= y < h):
            return 0
        position = np.searchsorted(self.analysis.index[i], y * w + x)
        index = self.analysis.index[i]
        return int(self.analysis.label[i][position]) if position < len(index) and index[position] == y * w + x else 0

    def set_ignored(self, ignore):
        numbers = {self.table_model.number(index.row()) for index in self.table.selectionModel().selectedRows()}
        if not numbers:
            return
        self.ignored = self.ignored | numbers if ignore else self.ignored - numbers
        self.table_model.ignored = self.ignored
        self.state['ignored'] = [self.anchor(number) for number in sorted(self.ignored)]
        self.table.viewport().update()
        self.update_summary()
        self.show_layer()

    def anchor(self, number):
        """[foto, x, y] de um px do poro, em px da foto original."""
        i = int(self.analysis.pores['first'][number - 1])
        inside = self.analysis.index[i][self.analysis.label[i] == number]
        y, x = divmod(int(inside[len(inside) // 2]), self.analysis.shape[1])
        _, (y0, _), (x0, _) = self.analysis.box
        layer = int(self.analysis.layers[i])
        px, py, scale = np.linalg.inv(self.matrix(layer)) @ (x + x0 + 0.5, y + y0 + 0.5, 1)
        return [self.images.names()[layer], float(px / scale), float(py / scale)]

    def update_summary(self):
        self.summary = self.analysis.summary(self.ignored)
        self.show_results()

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
        for widget in (self.exportButton, self.ignoreButton, self.restoreButton):
            widget.setEnabled(done and len(self.analysis) > 0)
        if not done:
            self.resultLabel.setText(tr("Clique em Medir. Só a parte dentro dos cortes da área Volume é medida."))
            self.reliabilityLabel.setText(tr("Aparece aqui depois da medição."))
            self.chart.set_values(np.zeros(0), self.unit)
            return
        self.resultLabel.setText("<br>".join(f"{title}: <b>{value}</b>" for title, value in self.summary_lines()))
        self.reliabilityLabel.setText(self.reliability_text())
        keep = np.ones(len(self.analysis), bool)
        keep[[number - 1 for number in self.ignored]] = False
        self.chart.set_values(self.analysis.pores['diameter'][keep], self.unit)

    def names(self):
        """(nome do que é medido em títulos, porosidade ou fração)"""
        if self.analysis.settings.bright:
            return tr("Partículas"), tr("Fração em volume")
        return tr("Poros"), tr("Porosidade")

    def summary_lines(self):
        """[(título, valor)] do resumo, para a tela."""
        s, unit = self.summary, self.unit
        objects, fraction = self.names()
        lines = [(fraction, percent(s['porosity']))]
        if s['interval']:
            lines.append((tr("Intervalo de 95 %"), tr("{low} a {high}", low=percent(s['interval'][0]),
                                                     high=percent(s['interval'][1]))))
        lines += [(objects, str(s['count'])),
                  (tr("Diâmetro mediano"), f"{short(s['median_diameter'])} {unit}"),
                  (tr("Maior diâmetro"), f"{short(s['largest_diameter'])} {unit}"),
                  (tr("Volume analisado"), f"{short(s['analysed_volume'])} {unit}³"),
                  (tr("Fora da análise"), percent(s['excluded'])),
                  (tr("Descartado como ruído"), percent(s['noise']))]
        if self.analysis.marks:
            lines.append((tr("Indentações reconhecidas"), str(self.count_marks())))
        return lines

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
        sentences = [
            tr("O intervalo de 95 % vem da diferença entre 16 blocos da área analisada.")
            if r['spread'] is not None else tr("A área é pequena demais para estimar a variação."),
            tr("Com o limiar 10 tons abaixo ou acima, a fração iria de {low} a {high}.",
               low=percent(low), high=percent(high))]
        if r['height'] < r['width']:
            sentences.append(tr(
                "As camadas somam {height} {unit} de altura, menos que a largura típica de um poro, {width} {unit}. "
                "O número vale para esta região, quase como uma foto só, e não para a peça inteira.",
                height=short(r['height']), width=short(r['width']), unit=unit))
        text = paragraph(fraction, r['porosity'], sentences)

        text += paragraph(tr("Volume de cada poro"), r['volume'], [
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
                "Para a próxima amostra: um poro típico daqui tem {width} {unit} de largura. Fotos a cada {step} {unit} "
                "ou menos dariam {n} fatias a ele. A camada mais grossa hoje tem {thickest} {unit}.",
                width=short(r['width']), step=short(r['step']), n=SHAPE_SLICES,
                thickest=short(r['thickest']), unit=unit) + "</p>"
        return text

    def show_layer(self, *_):
        """Foto da camada com os poros medidos ou, antes de medir, com o que o limiar pega."""
        if self.photos is None or not self.volume.manager.is_grayscale or not len(self.photos):
            self.layerLabel.setText("")
            return
        layer = min(self.layerSlider.value(), len(self.photos) - 1)
        names = self.images.names()
        self.layerLabel.setText(tr("Camada {n} de {total}", n=layer + 1, total=len(self.photos)))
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
            mask = photo >= threshold if self.phaseCombo.currentData() else photo < threshold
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
        number = self.number_at(int(found[0]), x - x0, y - y0) if len(found) else 0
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
        path = self.ask_path(tr("Exportar tabelas"), "poros.csv", "CSV (*.csv)")
        if path is None:
            return
        path = path.with_suffix('.csv')
        stem = path.stem
        others = {'layers': path.with_name(f"{stem}_{tr('camadas')}.csv"),
                  'summary': path.with_name(f"{stem}_{tr('resumo')}.csv")}
        existing = [p.name for p in others.values() if p.exists()]
        if existing and QMessageBox.question(
                self, tr("Exportar tabelas"),
                tr("Estes arquivos já existem: {names}. Substituir?", names=", ".join(existing))) != QMessageBox.Yes:
            return
        if self.save(lambda: self.write_tables(path, others['layers'], others['summary'])):
            QMessageBox.information(self, tr("Exportar tabelas"), tr(
                "Três tabelas gravadas: {pores}, {layers} e {summary}.",
                pores=path.name, layers=others['layers'].name, summary=others['summary'].name))

    def write_tables(self, pores_path, layers_path, summary_path):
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

        objects, fraction = self.names()
        names = self.images.names()
        top = np.cumsum(self.analysis.thickness) - self.analysis.thickness
        write_table(layers_path, [
            tr("Imagem"), tr("Início em Z ({unit})", unit=unit), tr("Espessura ({unit})", unit=unit),
            tr("Área analisada ({unit}²)", unit=unit), tr("Fração em área (%)"), objects],
            [[names[layer], top[i], self.analysis.thickness[i], s['layer_area'][i], 100 * s['layer_fraction'][i],
              int(s['layer_count'][i])] for i, layer in enumerate(self.analysis.layers)], decimal)

        settings = self.analysis.settings
        interval = s['interval'] or (None, None)
        r = reliability(self.analysis, s, self.ignored)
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
            [tr("Confiança: volume de cada poro"), levels['volume'], ""],
            [tr("Confiança: forma e orientação"), levels['shape'], ""],
            [tr("Limiar"), settings.threshold, tr("tom de cinza")],
            [tr("Mede o que é"), tr("claro") if settings.bright else tr("escuro"), ""],
            [tr("Menor tamanho"), settings.min_voxels, "px"],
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
        path = self.ask_path(tr("Exportar mapa dos poros"), "mapa.tif", "TIFF (*.tif)")
        if path is None:
            return
        analysis = self.analysis
        centres, step, _ = uniform_slices(analysis.thickness, self.label_step())
        dtype = np.uint16 if len(analysis) < 2 ** 16 else np.int32
        self.save(lambda: write_tiff(
            path.with_suffix('.tif'), label_pages(analysis, self.label_step(), self.ignored), len(centres),
            analysis.shape, dtype, analysis.pixel, step, self.unit))

    def export_mesh(self):
        path = self.ask_path(tr("Exportar malha dos poros"), "poros.stl", "STL (*.stl);;PLY (*.ply)")
        if path is None:
            return
        if path.suffix.lower() not in ('.stl', '.ply'):
            path = path.with_name(path.name + '.stl')
        used = []

        def write():
            made = pore_mesh(self.analysis, self.ignored, max_faces=MAX_FACES)
            if made is None:
                raise ExportError(tr("Não há poros para exportar."))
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
            self.volume = self.photos = self.analysis = None
            self.table_model.set_analysis(None, self.unit, set())
        super().closeEvent(event)
