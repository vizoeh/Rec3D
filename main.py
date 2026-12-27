import os
os.environ['QT_API'] = 'pyside6'     # pyvistaqt e superqt usariam o PyQt5, se ele ainda estiver instalado

import background
import photos
from startup import startup
from volume_processing import VolumeManager
from voxel_view import VoxelBuilder, VoxelRequest, build_mesh
from project import save_project, load_project, ProjectError
from dialogs import UNITS
from help_window import VERSION
from histogram import Histogram, tone_histogram
from i18n import tr
from images_area import ImagesArea, number, significant
from language_menu import apply_language
from layer_panel import LayerPanel, read_thumbnails
from menus import IMAGES, REPORT, VOLUME, Menus
from panel import NumberSpin, PanelMixin
from scale import METERS, ScaleManager
from export_dialog import ExportDialog
from photo_view import CLICK_DISTANCE, CROP, SELECT
from phases import load_state as load_phases
from pores_window import PoresWindow
from report_area import ReportArea
from start_page import StartPage, encode_thumbnail
import i18n
import pointer
import preferences
import theme
import workspace
from undo import History, share_all
from textured_face import TexturedFace

import copy, sys, ctypes, json
from contextlib import contextmanager
from pathlib import Path

import pyvista as pv
import numpy as np

from PySide6.QtWidgets import (QWidget, QHBoxLayout, QVBoxLayout, QPushButton, QFileDialog, QLabel, QFrame,
                               QMainWindow, QStackedWidget, QApplication, QSpinBox, QMessageBox, QComboBox, QDoubleSpinBox, QScrollArea,
                               QButtonGroup, QCheckBox, QGridLayout)
from PySide6.QtCore import QEvent, QObject, Signal, QLocale, Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QIcon
from pyvistaqt import QtInteractor
from superqt import QRangeSlider
from vtkmodules.vtkRenderingCore import vtkCellPicker

####### VOLUME. #######

PICTURE_SCALE = 2       # Px da vista do relatório para cada px da tela
SLIDER_STEPS = 1000     # Passos do corte em Z, e em X e Y até um volume ser aberto


def photo_pixel(x, unit_x, y, unit_y):
    """ (largura, altura, unidade) do px das fotos. Sem escala, ou com unidades diferentes, conta em px. """
    return (x, y, unit_x) if unit_x == unit_y != "px" else (1.0, 1.0, "px")


def with_unit(value, unit):
    return f"{significant(value)} {unit}".rstrip()


class MeasurementTool(QObject):
    """
    Mede a distância entre dois pontos clicados no volume, com o botão esquerdo ou o direito.
    Arrastar continua girando e aproximando: só conta como clique o gesto que quase não se move.
    Os pontos ficam em px internos do volume: mudar o exagero de Z redesenha a linha e mantém a medida.
    """
    MARKS = ('measure_points', 'measure_line', 'measure_text')

    def __init__(self, plotter, scale_manager, changed):
        super().__init__(plotter)
        self.plotter = plotter
        self.scale_manager = scale_manager
        self.changed = changed      # Chamada a cada clique
        self.points = []
        self.measuring = False
        self.missed = False         # O último clique não pegou o volume
        self._press = None          # Onde o botão foi apertado, em px de tela
        plotter.installEventFilter(self)

    def start_measurement(self):
        self.clear_measurement()    # Também desliga uma medição que não terminou
        self.measuring = True
        self.plotter.setCursor(Qt.CrossCursor)

    def eventFilter(self, _, event):
        if self.measuring and event.type() in (QEvent.MouseButtonPress, QEvent.MouseButtonRelease):
            position = event.position()
            if event.type() == QEvent.MouseButtonPress:
                self._press = position if event.button() in (Qt.LeftButton, Qt.RightButton) else None
            elif self._press is not None:
                moved = (position - self._press).manhattanLength()
                self._press = None
                if moved < CLICK_DISTANCE:
                    self.on_click(position)
        return False    # O giro e o zoom do 3D também recebem o evento

    def on_click(self, position):
        """position: em px de tela, a partir do canto superior esquerdo da vista."""
        width, height = self.plotter.render_window.GetSize()    # Maior que a do Qt com o zoom do Windows
        picker = vtkCellPicker()
        picker.Pick(position.x() * width / self.plotter.width(),
                    height - 1 - position.y() * height / self.plotter.height(), 0, self.plotter.renderer)
        self.missed = picker.GetActor() is None
        if self.missed:
            self.changed()
        else:
            self.on_point_picked(picker.GetPickPosition())

    def on_point_picked(self, point):
        if not self.measuring or len(self.points) >= 2:
            return
        self.points.append(np.array(point, float) / (1, 1, self.scale_manager.z_factor()))
        if len(self.points) == 2:
            self.stop()
        self.redraw()
        self.plotter.render()
        self.changed()

    def stop(self):
        self.measuring = self.missed = False
        self._press = None
        self.plotter.unsetCursor()

    def result(self):
        """O mesmo que ScaleManager.measure(), ou None se faltam pontos."""
        if len(self.points) < 2:
            return None
        return self.scale_manager.measure(*np.abs(self.points[1] - self.points[0]))

    @staticmethod
    def label(result):
        """Texto sobre a reta. Sem o total, diz que a distância é só a vista de cima."""
        if result['total']:
            return with_unit(*result['total'])
        plane = result['plane']
        if plane and plane[0]:
            return tr("{distance} no plano XY", distance=with_unit(*plane))
        return tr("{distance} em Z", distance=with_unit(*result['z']))

    def redraw(self):
        """Refaz as marcas. Quem chama renderiza."""
        for name in self.MARKS:
            self.plotter.remove_actor(name, render=False)
        if not self.points:
            return
        points = np.array(self.points) * (1, 1, self.scale_manager.z_factor())
        style = {'color': theme.MARK, 'pickable': False, 'reset_camera': False, 'lighting': False,
                 'render': False}
        actors = [self.plotter.add_mesh(pv.PolyData(points), point_size=theme.px(12), render_points_as_spheres=True,
                                        name='measure_points', **style)]
        result = self.result()
        if result:
            actors.append(self.plotter.add_mesh(
                pv.Line(*points), line_width=theme.px(3), name='measure_line', **style))
            self.plotter.add_point_labels(
                [points.mean(axis=0)], [self.label(result)],
                point_size=0, font_size=theme.px(14), text_color=theme.MARK, shape_color=theme.MARK_OUTLINE,
                shape_opacity=1, margin=theme.px(4), always_visible=True, pickable=False,
                reset_camera=False, name='measure_text', render=False)
        for actor in actors:    # Por cima de tudo: a reta passa por dentro do volume
            actor.mapper.SetResolveCoincidentTopologyToPolygonOffset()
            actor.mapper.SetRelativeCoincidentTopologyLineOffsetParameters(0, -66000)
            actor.mapper.SetRelativeCoincidentTopologyPointOffsetParameter(-66000)

    def clear_measurement(self):
        self.stop()
        self.points = []
        self.redraw()
        self.plotter.render()

class VolumeWidget(PanelMixin, QWidget):
    scale_changed = Signal()
    grayscale_requested = Signal()
    pores_requested = Signal()

    def __init__(self):
        super().__init__()

        self.path = workspace.root() / 'image_stack'
        self.memory = None
        self.scale_manager = ScaleManager()
        self.auto_exaggeration = True   # O usuário ainda não escolheu um valor
        self.drawn_z = None             # Quanto o desenho está esticado em Z
        self.framed = False # A câmera já foi enquadrada no volume?

        # --- 1. Backend Validado ---
        self.manager = VolumeManager()
        
        # Dicionário para gerenciar os atores (telas 3D)
        self.actors = {} 
        self.faces = {}         # Geometria e textura de cada face, reaproveitadas a cada desenho
        
        # Estado dos cortes (0 a 100%)
        self.cut_ranges = {
            'x': (0, 100), 
            'y': (0, 100), 
            'z': (0, 100)
        }

        # ======================================================== Estado do modo de visualização
        self.visualization_mode = 'planes'  # 'planes' ou 'voxels'
        
        # Parâmetros do modo voxel
        self.voxel_threshold = 128
        self.voxel_inverted = False     # Mostra o que está abaixo do limiar: os poros
        self.photo_names = []           # Nome da foto de cada camada
        self.own_thresholds = {}        # {nome da foto: limiar}. As outras seguem o threshold_spin
        self.voxel_resolution = 2
        self.voxel_limit = 2000000
        
        # Cache de voxels
        self.voxel_actor = None
        self.voxel_builder = VoxelBuilder(self)
        self.voxel_builder.ready.connect(self._show_voxels)
        # =======================================================

        # --- 2. Interface Gráfica ---
        self.main_layout = QHBoxLayout(self)
        self.main_layout.setContentsMargins(0, 0, 0, 0)
        self.main_layout.setSpacing(0)
        
        # A. Visualizador 3D
        self.frame_3d = QFrame()
        self.layout_3d = QVBoxLayout(self.frame_3d)
        self.layout_3d.setContentsMargins(0, 0, 0, 0)
        self.plotter = QtInteractor(self.frame_3d)
        self.layout_3d.addWidget(self.plotter.interactor)
        
        self.measurement_tool = MeasurementTool(self.plotter, self.scale_manager, self.show_measurement)
        
        # B. Painel lateral. Rola: sem isto, a janela não caberia em telas de 768 px de altura
        self.controls_scroll = QScrollArea()
        self.controls_scroll.setObjectName('panel')
        self.controls_scroll.setWidgetResizable(True)
        self.controls_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.controls_scroll.setFixedWidth(theme.px(312))
        self.controls_scroll.setWidget(self._build_controls())

        self.main_layout.addWidget(self.frame_3d, stretch=1)
        self.main_layout.addWidget(self.controls_scroll)
        self.toggle_voxel_mode()
        self.show_measurement()
        self.on_scale_changed()
        self.update_theme()

    def _build_controls(self):
        panel = QFrame()
        panel.setObjectName('panelBody')
        column = QVBoxLayout(panel)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        self._build_mode(column)
        # Cada modo mostra só os seus controles
        self.faces_box, self.voxel_box = QWidget(), QWidget()
        for box, build in ((self.faces_box, self._build_faces), (self.voxel_box, self._build_voxels)):
            layout = QVBoxLayout(box)
            layout.setContentsMargins(0, 0, 0, 0)
            build(layout)
            column.addWidget(box)
        self._build_exaggeration(column)
        self._build_cuts(column)
        self._build_measurement(column)
        self._build_scale(column)
        column.addStretch()
        return panel

    def _build_mode(self, column):
        section = self._section(column, tr("Mostrar"))
        self.btn_planes_mode = self._button(
            tr("Fotos"), self.toggle_voxel_mode, tr("As fotos nas seis faces do volume."))
        self.btn_voxel_mode = self._button(
            tr("Voxels"), self.toggle_voxel_mode, tr("Só o que tem tom igual ou acima do limiar, em blocos."))
        group = QButtonGroup(self)
        for button in (self.btn_planes_mode, self.btn_voxel_mode):
            button.setCheckable(True)
            group.addButton(button)
        self.btn_planes_mode.setChecked(True)
        self.btn_voxel_mode.setEnabled(False)
        self._row(section, self.btn_planes_mode, self.btn_voxel_mode, stretch=True)
        # O motivo de os voxels não estarem disponíveis fica à vista
        self.color_note = self._note(section)
        self.color_note.setText(tr("Os voxels precisam das fotos em escala de cinza."))
        self.convertButton = self._button(
            tr("Converter para escala de cinza"), self.grayscale_requested.emit,
            tr("Converte todas as imagens. Só Voltar às originais traz as cores de volta."))
        section.addWidget(self.convertButton)
        self.color_note.hide()
        self.convertButton.hide()

    def _build_faces(self, column):
        section = self._section(column, tr("Interpolação"))
        self.interpolCombo = QComboBox()
        for text, mode in ((tr("Sem interpolação"), 'none'), (tr("Linear"), 'adaptive'),
                           (tr("Cúbica suave (recomendada)"), 'cubic')):
            self.interpolCombo.addItem(text, mode)
        self.interpolCombo.setToolTip(tr(
            "Como preencher as laterais entre uma foto e a seguinte.\n"
            "Linear: o tom muda em linha reta, e uma faixa pode aparecer na altura de cada foto.\n"
            "Cúbica suave: sem essas faixas, e só com tons entre os das duas fotos vizinhas."))
        self.interpolCombo.currentIndexChanged.connect(self.sync_interpol)
        section.addWidget(self.interpolCombo)

    def _build_voxels(self, column):
        section = self._section(column, tr("Limiar"))
        self.invertCheck = QCheckBox(tr("Inverter: ver a parte escura"))
        self.invertCheck.setToolTip(tr("Mostra o que é mais escuro que o limiar, no lugar do material.\n"
                                       "As fotos não mudam. A medida e a exportação da malha seguem o que está na tela."))
        self.invertCheck.toggled.connect(self.on_voxel_param_changed)
        section.addWidget(self.invertCheck)
        self.histogram = Histogram()
        self.histogram.moved.connect(self.preview_threshold)
        self.histogram.released.connect(self.on_voxel_param_changed)
        section.addWidget(self.histogram)
        self.histogram_timer = QTimer(self, interval=150, singleShot=True)
        self.histogram_timer.timeout.connect(self.update_histogram)

        self.threshold_spin = QSpinBox()
        self.threshold_spin.setRange(0, 255)
        self.threshold_spin.setValue(self.voxel_threshold)
        self.threshold_spin.setKeyboardTracking(False)
        self.threshold_spin.valueChanged.connect(self.on_voxel_param_changed)
        self.thresholdLabel = QLabel(tr("Tom mínimo"))
        self._row(section, self.thresholdLabel, self.threshold_spin)
        self.ownNote = self._note(section)
        self.ownNote.hide()
        self.shareValue = self._value(section, tr("Acima do limiar"))
        self.belowValue = self._value(section, tr("Abaixo do limiar"))
        section.addWidget(self._button(tr("Medir objetos…"), self.pores_requested.emit,
                                       tr("Poros, partículas, grãos, fibras: volume, tamanho e forma de cada um, e quanto confiar nos números.")))

        self.resolution_spin = QSpinBox()
        self.resolution_spin.setRange(1, 8)
        self.resolution_spin.setValue(self.voxel_resolution)
        self.resolution_spin.setSuffix(" px")
        self.resolution_spin.setToolTip(tr("Lado de cada bloco. Não muda as porcentagens."))
        self.resolution_spin.setKeyboardTracking(False)
        self.resolution_spin.valueChanged.connect(self.on_voxel_param_changed)
        self._row(section, tr("Tamanho do voxel"), self.resolution_spin)

        self.limit_spin = QSpinBox()
        self.limit_spin.setRange(10000, 10000000)
        self.limit_spin.setSingleStep(100000)
        self.limit_spin.setValue(self.voxel_limit)
        self.limit_spin.setGroupSeparatorShown(True)
        self.limit_spin.setKeyboardTracking(False)
        self.limit_spin.setToolTip(tr("Acima disso, o voxel aumenta sozinho para o desenho não travar."))
        self.limit_spin.valueChanged.connect(self.on_voxel_param_changed)
        self._row(section, tr("Limite de faces"), self.limit_spin)
        self.voxel_info_label = self._note(section)

    def _build_exaggeration(self, column):
        section = self._section(column, tr("Exagero de Z"))
        self.exaggerationSpin = NumberSpin()
        self.exaggerationSpin.setRange(0.001, 1000000)
        self.exaggerationSpin.setDecimals(3)
        self.exaggerationSpin.setValue(1)
        self.exaggerationSpin.setSuffix(" ×")
        self.exaggerationSpin.setKeyboardTracking(False)
        self.exaggerationSpin.setStepType(QDoubleSpinBox.AdaptiveDecimalStepType)
        self.exaggerationSpin.setToolTip(tr("Quantas vezes desenhar a altura maior que a real."))
        self.exaggerationSpin.valueChanged.connect(self.set_exaggeration)
        self.realButton = self._button(tr("Real"), lambda: self.set_exaggeration(1), tr("Mesma proporção da amostra."))
        self.autoButton = self._button(
            tr("Automático"), lambda: self.set_exaggeration(None), tr("Escolhe um valor que deixa as camadas visíveis."))
        self._row(section, self.exaggerationSpin, self.realButton, self.autoButton)
        self.exaggerationNote = self._note(section)

    def _build_cuts(self, column):
        section = self._section(column, tr("Cortes"))
        self.sliders, self.cut_labels = {}, {}
        for axis in 'xyz':
            self.create_slider(section, axis)
        self.wholeButton = self._button(tr("Mostrar inteiro"), self.reset_cuts)
        self.wholeButton.setEnabled(False)
        section.addWidget(self.wholeButton)

    def _build_measurement(self, column):
        section = self._section(column, tr("Medir no volume"))
        self.btn_measure = self._button(tr("Medir"), self.start_measurement, tr("Clique em dois pontos do volume."))
        self.btn_measure.setCheckable(True)     # Fica marcado enquanto espera os cliques
        self.btn_clear_measure = self._button(tr("Limpar"), self.clear_measurement)
        self._row(section, self.btn_measure, self.btn_clear_measure, stretch=True)
        self.measureValues = QWidget()
        rows = QVBoxLayout(self.measureValues)
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(theme.px(7))
        self.measureFields = {key: self._value(rows, text) for key, text in (
            ('total', tr("Distância")), ('plane', tr("No plano XY")), ('x', tr("Em X")), ('y', tr("Em Y")), ('z', tr("Em Z")))}
        section.addWidget(self.measureValues)
        self.measure_result = self._note(section)

    def _build_scale(self, column):
        section = self._section(column, tr("Escala"))
        self.pixelValue = self._value(section, tr("Tamanho do pixel"))
        self.heightUnitValue = self._value(section, tr("Unidade das alturas"))
        self.typeScaleButton = self._button(
            tr("Digitar o tamanho do pixel"), lambda: self.scale_box.setVisible(self.typeScaleButton.isChecked()),
            tr("A área Imagens também lê o valor da barra gravada na foto."))
        self.typeScaleButton.setCheckable(True)
        section.addWidget(self.typeScaleButton)
        self.scale_box = QWidget()
        rows = QVBoxLayout(self.scale_box)
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(theme.px(7))
        fields = []
        for axis in 'XY':
            spin, combo = NumberSpin(), QComboBox()
            spin.setDecimals(5)
            spin.setRange(0.00001, 10000.0)
            spin.setValue(1.0)
            spin.valueChanged.connect(self.on_scale_changed)
            combo.addItems(UNITS)
            combo.currentTextChanged.connect(self.on_scale_changed)
            self._row(rows, axis, spin, combo)
            fields += [spin, combo]
        self.scale_x_spin, self.unit_x_combo, self.scale_y_spin, self.unit_y_combo = fields
        section.addWidget(self.scale_box)
        self.scale_box.hide()

    def update_theme(self):
        """ Fundo, eixos e aviso do 3D. As fotos e os voxels não mudam. """
        self.plotter.set_background(theme.current.viewer)
        self.plotter.add_axes(color=theme.current.text)
        self.show_exaggeration()
        self.histogram.update()
        for slider in self.sliders.values():
            # barColor só vale com a janela em foco; sem foco, o superqt volta ao azul dele
            slider.setProperty('barColor', QBrush(QColor(theme.current.accent_text)))
            slider._style.brush_inactive = theme.current.accent_text

    def sync_interpol(self):
        self.manager.set_interpolation(self.interpolCombo.currentData())
        self.refresh_view()

    def create_slider(self, section, axis):
        label = self._value(section, tr("Corte {axis}", axis=axis.upper()))
        slider = QRangeSlider(Qt.Horizontal)
        slider.setRange(0, SLIDER_STEPS)
        slider.setValue((0, SLIDER_STEPS))
        slider.valueChanged.connect(
            lambda value: self.update_range(tuple(100 * v / slider.maximum() for v in value), axis))
        section.addWidget(slider)
        self.sliders[axis], self.cut_labels[axis] = slider, label
        self.show_cut(axis)

    def show_cut(self, axis):
        low, high = self.cut_ranges[axis]
        self.cut_labels[axis].setText(tr("{low} a {high}%", low=round(low), high=round(high)))

    def reset_cuts(self):
        for slider in self.sliders.values():
            slider.blockSignals(True)
            slider.setValue((slider.minimum(), slider.maximum()))
            slider.blockSignals(False)
        for axis in self.sliders:
            self.cut_ranges[axis] = (0, 100)
            self.show_cut(axis)
        self.wholeButton.setEnabled(False)
        self.refresh_view()

    def put_cuts(self, cuts):
        """cuts: {eixo: (de, até)} em %. Não redesenha."""
        for axis, slider in self.sliders.items():
            slider.blockSignals(True)
            slider.setValue(tuple(round(v / 100 * slider.maximum()) for v in cuts[axis]))
            slider.blockSignals(False)
            self.cut_ranges[axis] = tuple(cuts[axis])
            self.show_cut(axis)
        self.wholeButton.setEnabled(any(cut != (0, 100) for cut in self.cut_ranges.values()))

    def fit_sliders(self):
        """Cada passo do corte vale 1 px em X e Y. Em Z, onde as camadas não têm px, 0,1% da altura."""
        _, height, width = self.manager.dims
        for axis, steps in (('x', width), ('y', height), ('z', SLIDER_STEPS)):
            slider = self.sliders[axis]
            slider.blockSignals(True)
            slider.setRange(0, steps)
            slider.setValue(tuple(round(v / 100 * steps) for v in self.cut_ranges[axis]))
            slider.blockSignals(False)

    def reload_volume(self):
        """Lê o disco novamente e atualiza a textura. A câmera só muda se as fotos mudaram de tamanho."""
        if not self.path:
            print("Nenhuma pasta definida para atualizar.")
            return

        print(f"Recarregando imagens de: {self.path}")
        
        size = self.manager.dims[1:3]
        # Força o Backend a reler os arquivos do disco
        success = background.run(lambda progress: self.manager.load_stack(self.path, progress),
                                 self.window(), tr("Montando o volume…"))
        
        if success and self.manager.dims[1:3] != size:
            # Recorte ou redução: a câmera e os pontos da medida valiam para o tamanho anterior
            self.framed = False
            self.measurement_tool.clear_measurement()
            self.show_measurement()
        if success:
            # Atualiza a geometria (caso o número de imagens tenha mudado) e as texturas
            if self.memory is not None:
                self.manager.set_layer_data(self.memory)
            self.fit_sliders()
        # Verifica grayscale e habilita botão voxel
        gray = self.manager.is_grayscale
        self.btn_voxel_mode.setEnabled(gray)
        self.color_note.setVisible(success and not gray)
        self.convertButton.setVisible(success and not gray)
        if not gray and self.btn_voxel_mode.isChecked():
            self.set_voxel_mode(False)

        self.update_exaggeration()
        self.refresh_view()
        if success and not self.framed:
            # Sem isto, a câmera começa dentro do volume e a tela parece vazia
            self.plotter.reset_camera()
            self.framed = True

    def update_range(self, value, axis):
        """Atualiza estado interno e redesenha"""
        self.cut_ranges[axis] = value
        self.show_cut(axis)
        self.wholeButton.setEnabled(any(tuple(cut) != (0, 100) for cut in self.cut_ranges.values()))
        self.refresh_view()

    def refresh_view(self):
        """Redesenha o modo de visualização ativo"""
        if self.visualization_mode == 'voxels':
            self.update_voxel_view()
        else:
            self.update_volume_view()

    @contextmanager
    def single_render(self):
        """Agrupa as mudanças de cena do bloco em um único desenho no final."""
        self.plotter.suppress_rendering = True
        try:
            yield
        finally:
            self.plotter.suppress_rendering = False
            self.plotter.render()

    def get_cut_box(self):
        """
        Converte os sliders (0 a 100%) para pixels do volume; Z pode ser fracionário.
        Retorna ((iz_min, iz_max), (iy_min, iy_max), (ix_min, ix_max)).
        """
        d, h, w = self.manager.dims[:3]
        box = []
        # Z não é arredondado: as camadas têm espessura exata
        total = self.manager.total_z_height
        low, high = (value / 100 * total for value in self.cut_ranges['z'])
        thinnest = total / 1000
        low = min(low, total - thinnest)
        box.append((low, max(high, low + thinnest)))
        for axis, size in (('y', h), ('x', w)):
            low, high = self.cut_ranges[axis]
            # Garante pelo menos 1 pixel, sem sair do volume
            start = min(round(low/100 * size), size - 1)
            end = max(round(high/100 * size), start + 1)
            box.append((start, end))
        return tuple(box)

    def receive_geometry_data(self, data):
        """Recebe [(início, espessura), ...] calculados na área Imagens"""
        print("VolumeWidget: Recebendo geometria...")
        self.memory = data
        self.manager.set_layer_data(data)
        self.update_exaggeration()
        self.refresh_view()

    def update_volume_view(self):
        """
        Redesenha as 6 faces do volume recortado.

        No espaço 3D o volume fica girado 180° em torno de Y (X e Z invertidos), com
        a imagem 00 no topo. O modo voxel usa a mesma convenção.
        """
        if self.manager.volume is None: 
            return

        with self.single_render():
            self._draw_planes()
            self.apply_z_scale()

    def _draw_planes(self):
        manager, box = self.manager, self.get_cut_box()
        for name, axis, index, corners, crop in self._faces(box):
            if axis == 'z':     # Foto inteira: o recorte só muda o trecho mostrado
                key = (manager.revision, axis, index)
                read = lambda index=index: manager.volume[index]
            else:
                key = (manager.revision, axis, index, box[0], manager.interpolation_mode)
                read = lambda axis=axis, index=index: manager.get_side(axis, index, *box[0])
            face = self.faces.setdefault(name, TexturedFace())
            face.update(corners, crop, key, read)
            if name not in self.actors:
                self.actors[name] = self.plotter.add_actor(face.actor, name=name, reset_camera=False)[0]

    def _faces(self, box):
        """
        As 6 faces do recorte: (nome, eixo, índice no eixo, cantos no espaço 3D, trecho da textura).

        A textura tem as linhas da foto (ou Z, nas laterais) na vertical e as colunas na
        horizontal. Os cantos e o trecho seguem a mesma ordem.
        """
        (z0, z1), (y0, y1), (x0, x1) = box
        height, width = self.manager.dims[1:3]
        total = self.manager.total_z_height

        def corners(points):    # X e Z invertidos, como em update_volume_view
            return [(width - x, y, total - z) for x, y, z in points]

        order = ((0, 0), (1, 0), (1, 1), (0, 1))
        across = [(x0, x1)[u] / width for u, _ in order], [(y0, y1)[v] / height for _, v in order]
        along_y = [(y0, y1)[u] / height for u, _ in order], [v for _, v in order]
        along_x = [(x0, x1)[u] / width for u, _ in order], [v for _, v in order]
        first, last = (int(self.manager.layer_index(z)) for z in (z0, np.nextafter(z1, z0)))
        for name, z, index in (("Bottom", z0, first), ("Top", z1, last)):
            yield name, 'z', index, corners([((x0, x1)[u], (y0, y1)[v], z) for u, v in order]), across
        for name, x, index in (("Left", x0, x0), ("Right", x1, x1 - 1)):
            yield name, 'x', index, corners([(x, (y0, y1)[u], (z0, z1)[v]) for u, v in order]), along_y
        for name, y, index in (("Back", y0, y0), ("Front", y1, y1 - 1)):
            yield name, 'y', index, corners([((x0, x1)[u], y, (z0, z1)[v]) for u, v in order]), along_x

# ====================================================================

    def set_voxel_mode(self, active):
        (self.btn_voxel_mode if active else self.btn_planes_mode).setChecked(True)
        self.toggle_voxel_mode()

    def toggle_voxel_mode(self):
        '''Passa para o modo marcado nos botões e mostra só os controles dele'''
        voxels = self.btn_voxel_mode.isChecked()
        self.visualization_mode = 'voxels' if voxels else 'planes'
        self.faces_box.setVisible(not voxels)
        self.voxel_box.setVisible(voxels)
        if voxels:
            self.on_voxel_param_changed()   # Já com os valores mostrados nos campos
            return
        self.voxel_builder.cancel()
        if self.voxel_actor:
            self.plotter.remove_actor(self.voxel_actor)
            self.voxel_actor = None
        self.update_volume_view()

    def on_voxel_param_changed(self):
        '''Callback para mudanças nos parâmetros'''
        self.voxel_inverted = self.invertCheck.isChecked()
        self.thresholdLabel.setText(tr("Abaixo do tom") if self.voxel_inverted else tr("Tom mínimo"))
        self.histogram.set_threshold(self.threshold_spin.value(), self.voxel_inverted)
        if self.visualization_mode == 'voxels':
            self.voxel_threshold = self.threshold_spin.value()
            self.voxel_resolution = self.resolution_spin.value()
            self.voxel_limit = self.limit_spin.value()
            self.update_voxel_view()

    def preview_threshold(self, value):
        """Durante o arraste no histograma: só os números. Os voxels são refeitos ao soltar."""
        self.threshold_spin.blockSignals(True)
        self.threshold_spin.setValue(value)
        self.threshold_spin.blockSignals(False)
        self.show_share(self.histogram.fraction())

    def show_share(self, above):
        self.shareValue.setText(f"{number(above * 100, 2)}%")
        self.belowValue.setText(f"{number(100 - above * 100, 2)}%")

    def visible_solid(self):
        """
        (volume, limiar) do que os voxels mostram: o que é >= limiar. Invertido, vem o negativo do
        volume, e nele isso é o que está abaixo do limiar escolhido. As fotos não mudam.
        O limiar é um número ou, se alguma foto tem o seu, um array com um por camada.
        """
        threshold, own = self.threshold_spin.value(), self.own_layers()
        if own:
            threshold = np.full(len(self.manager.volume), threshold)
            threshold[list(own)] = list(own.values())
        if self.voxel_inverted:
            return self.manager.negative(), 256 - threshold
        return self.manager.volume, threshold

    def own_layers(self):
        """{índice da camada: limiar} das fotos do volume que não seguem o limiar geral."""
        return {i: self.own_thresholds[name] for i, name in enumerate(self.photo_names[:self.manager.dims[0]])
                if name in self.own_thresholds}

    def set_own_threshold(self, name, value=None):
        """Limiar só da foto `name`; None faz a foto voltar a seguir o geral."""
        if value is None:
            self.own_thresholds.pop(name, None)
        else:
            self.own_thresholds[name] = int(value)
        self.on_own_thresholds_changed()

    def clear_own_thresholds(self):
        self.own_thresholds.clear()
        self.on_own_thresholds_changed()

    def on_own_thresholds_changed(self):
        if self.histogram.layers is not None:
            self.histogram.own = self.own_layers()
        self.on_voxel_param_changed()

    def show_own_thresholds(self):
        n = len(self.own_layers())
        self.ownNote.setText(tr("1 foto usa um limiar próprio, escolhido em Medir objetos. Este é o das outras.") if n == 1 else
                             tr("{n} fotos usam um limiar próprio, escolhido em Medir objetos. Este é o das outras.", n=n))
        self.ownNote.setVisible(n > 0)

    def update_histogram(self):
        if self.manager.volume is not None and self.manager.is_grayscale:
            self.histogram.set_values(tone_histogram(
                self.manager.volume, self.manager.z_thicknesses, self.get_cut_box()), self.own_layers())

    def update_voxel_view(self):
        '''
        Refaz os voxels do recorte atual. Uma malha grande é calculada em segundo plano;
        até ela ficar pronta, aparece uma prévia com voxels maiores.
        '''
        if self.manager.volume is None or not self.manager.is_grayscale:
            return

        self.show_own_thresholds()
        self.histogram_timer.start()
        self._show_voxels(*self.voxel_builder.start(self._voxel_request()))

    def _voxel_request(self):
        volume, threshold = self.visible_solid()
        return VoxelRequest(volume, self.manager.z_edges, self.get_cut_box(), threshold, self.voxel_resolution, self.voxel_limit)

    def _show_voxels(self, mesh, stats):
        """stats é None quando a malha é só uma prévia, ou o erro que impediu a completa."""
        if self.visualization_mode != 'voxels':
            return      # O modo foi desligado enquanto a malha era calculada
        with self.single_render():
            self._draw_voxels(mesh)
            self.apply_z_scale()
        if stats is None:
            self.voxel_info_label.setText(tr("Calculando…"))
        elif isinstance(stats, Exception):
            self.voxel_info_label.setText(tr("Não foi possível montar os voxels:\n{error}", error=stats))
        elif mesh is None:
            self.show_share(float(self.voxel_inverted))
            self.voxel_info_label.setText(tr("Nenhum px é mais escuro que este tom. Aumente o limiar.")
                                          if self.voxel_inverted else
                                          tr("Nenhum px chega a este tom. Diminua o limiar."))
        else:
            self.show_share(1 - stats['solid'] if self.voxel_inverted else stats['solid'])
            text = tr("{n} faces.", n=QLocale().toString(stats['faces']))
            if stats['resolution'] > self.voxel_resolution:
                text += " " + tr("Voxel aumentado para {size} px, para caber no limite.", size=stats['resolution'])
            self.voxel_info_label.setText(text)

    def _draw_voxels(self, mesh):
        # Remove planos
        for actor in self.actors.values():
            self.plotter.remove_actor(actor)
        self.actors.clear()

        # Remove voxel anterior
        if self.voxel_actor:
            self.plotter.remove_actor(self.voxel_actor)
            self.voxel_actor = None

        if mesh is not None:
            self.voxel_actor = self.plotter.add_mesh(
                mesh,
                color='white',
                show_edges=False,
                lighting=True,
                reset_camera=False
            )

    def _generate_voxel_mesh(self):
        """Malha dos voxels do recorte atual, sem segundo plano. Retorna (mesh, stats)."""
        return build_mesh(self._voxel_request())

    def on_scale_changed(self):
        """Atualiza o scale_manager quando valores mudam"""
        scale = self.scale_manager
        scale.set_scale('x', self.scale_x_spin.value(), self.unit_x_combo.currentText())
        scale.set_scale('y', self.scale_y_spin.value(), self.unit_y_combo.currentText())
        same = (scale.scale_x, scale.unit_x) == (scale.scale_y, scale.unit_y)
        x, y = with_unit(scale.scale_x, scale.unit_x), with_unit(scale.scale_y, scale.unit_y)
        self.pixelValue.setText(tr("não definido") if scale.unit_x not in METERS else x if same else f"{x} × {y}")
        self.update_exaggeration()
        self.scale_changed.emit()

    def set_heights(self, step, unit):
        """Alturas por px interno do volume e a unidade delas, que vêm da área Imagens."""
        self.scale_manager.z_step, self.scale_manager.height_unit = step, unit
        self.heightUnitValue.setText(unit or tr("não definida"))
        self.update_exaggeration()

    def set_exaggeration(self, value):
        """None: automático."""
        self.auto_exaggeration = value is None
        if value is not None:
            self.scale_manager.exaggeration = value
        self.update_exaggeration()

    def update_exaggeration(self):
        """Refaz o exagero automático e a altura desenhada. As texturas e a malha são as mesmas."""
        scale, before = self.scale_manager, self.drawn_z
        if self.auto_exaggeration and self.manager.volume is not None:
            scale.exaggeration = scale.auto_exaggeration(
                float(self.manager.total_z_height), max(self.manager.dims[1:3]))
        self.exaggerationSpin.blockSignals(True)
        self.exaggerationSpin.setValue(scale.exaggeration)
        self.exaggerationSpin.blockSignals(False)
        self.show_measurement()
        self.drawn_z = scale.z_factor()
        if self.drawn_z == before:
            self.show_exaggeration()
            return
        with self.single_render():
            self.apply_z_scale()
            self.measurement_tool.redraw()
            self.show_exaggeration()
            if self.framed:
                self.plotter.reset_camera()     # Mesma direção, com o volume inteiro na tela

    def apply_z_scale(self):
        """Estica em Z o que está desenhado. Não chama render()."""
        for actor in (*self.actors.values(), self.voxel_actor):
            if actor:
                actor.scale = (1, 1, self.scale_manager.z_factor())

    def show_exaggeration(self):
        scale = self.scale_manager
        times = number(scale.exaggeration)
        if not scale.z_is_known:
            note = tr("Falta a escala da foto ou a unidade das alturas para saber a proporção real.")
            label = tr("Z sem proporção definida")
        elif scale.exaggeration == 1:
            note, label = tr("Mesma proporção da amostra."), tr("Z em proporção real")
        else:
            note = tr("A altura está desenhada {times} vezes a real. As medidas não mudam.", times=times)
            label = tr("Exagero de Z: {times}×", times=times)
        self.exaggerationNote.setText(note)
        self.realButton.setEnabled(scale.exaggeration != 1)
        self.autoButton.setEnabled(not self.auto_exaggeration)
        # O aviso fica no 3D para aparecer também em uma captura de tela
        self.plotter.add_text(label, position='upper_left', font_size=theme.px(8), color=theme.current.text,
                              name='exaggeration', render=False)

    def fit(self):
        """Enquadra o volume sem mudar o ângulo."""
        self.plotter.reset_camera()
        self.plotter.render()

    def view_from(self, direction, up):
        """Olha para o volume de um lado. direction: do centro do volume para a câmera."""
        self.plotter.view_vector(direction, up)
        self.plotter.render()

    def real_geometry(self):
        """
        (dx, dy, espessura de cada camada, unidade), em tamanho real e sem o exagero.
        None se não há volume, escala da foto ou unidade das alturas.
        """
        if self.manager.volume is None:
            return None
        return self.scale_manager.real_sizes(self.manager.z_thicknesses)

    def set_pixel_size(self, size, unit):
        """ Define a escala de X e Y, que vêm da foto. Z depende das profundidades. """
        for spin, combo in ((self.scale_x_spin, self.unit_x_combo), (self.scale_y_spin, self.unit_y_combo)):
            spin.setValue(size)
            combo.setCurrentText(unit)

    def rescale_pixels(self, ratio):
        """ Mantém as medidas certas quando o tamanho das imagens muda. """
        for spin, combo in ((self.scale_x_spin, self.unit_x_combo), (self.scale_y_spin, self.unit_y_combo)):
            if combo.currentText() != "px":
                spin.setValue(spin.value() * ratio)

    def get_state(self):
        return {
            'cuts': {axis: [float(v) for v in cut] for axis, cut in self.cut_ranges.items()},
            # Dois campos, para versões anteriores do programa abrirem o projeto
            'interpolation': self.interpolCombo.currentData() != 'none',
            'interpolation_mode': self.interpolCombo.currentData() if self.interpolCombo.currentIndex() else 'adaptive',
            'voxel_mode': self.btn_voxel_mode.isChecked(),
            'voxel_threshold': self.threshold_spin.value(),
            'voxel_inverted': self.invertCheck.isChecked(),
            'own_thresholds': dict(self.own_thresholds),
            'voxel_resolution': self.resolution_spin.value(),
            'voxel_limit': self.limit_spin.value(),
            'scale': {
                'x': [self.scale_x_spin.value(), self.unit_x_combo.currentText()],
                'y': [self.scale_y_spin.value(), self.unit_y_combo.currentText()],
                # Não é lido aqui: o que a versão anterior precisa para medir igual
                'z': [1 / self.height_pixels(), self.scale_manager.height_unit or "px"],
            },
            'exaggeration': None if self.auto_exaggeration else self.scale_manager.exaggeration,
        }

    def height_pixels(self):
        """Quantos px de altura desenhada vale 1 unidade de altura: o Fator Z das versões anteriores."""
        return self.scale_manager.pixels_per_height() * self.scale_manager.exaggeration

    def get_camera(self):
        return [[float(v) for v in vector] for vector in self.plotter.camera_position]

    # Vistas para o relatório

    def get_look(self):
        """De onde se olha e o que aparece. O limiar e o exagero não entram: a vista refeita usa os do projeto."""
        return {'camera': self.get_camera(), 'cuts': {axis: [float(v) for v in cut] for axis, cut in self.cut_ranges.items()},
                'voxels': self.btn_voxel_mode.isChecked(), 'inverted': self.invertCheck.isChecked(),
                'interpolation': self.interpolCombo.currentData()}

    def set_look(self, look):
        for widget, change in ((self.invertCheck, lambda w: w.setChecked(look['inverted'])),
                               (self.interpolCombo, lambda w: w.setCurrentIndex(w.findData(look['interpolation'])))):
            widget.blockSignals(True)
            change(widget)
            widget.blockSignals(False)
        self.put_cuts(look['cuts'])
        self.manager.set_interpolation(look['interpolation'])
        self.set_voxel_mode(look['voxels'] and self.btn_voxel_mode.isEnabled())
        self.plotter.camera_position = look['camera']
        self.plotter.render()

    def take_picture(self):
        """A vista atual em um array RGB, com fundo de papel e sem o aviso do exagero, que vai na legenda."""
        self.voxel_builder.wait(QApplication.processEvents)     # Uma prévia não serve
        plotter = self.plotter
        # Os voxels são brancos e somem no branco
        background = theme.LIGHT.viewer if self.visualization_mode == 'voxels' else '#ffffff'
        plotter.remove_actor('exaggeration', render=False)
        plotter.add_axes(color=theme.LIGHT.text)
        plotter.set_background(background)
        try:
            return plotter.screenshot(return_img=True, scale=PICTURE_SCALE)
        finally:
            self.update_theme()
            plotter.render()

    def set_state(self, state, layers, camera=None):
        """ As imagens já devem estar na pasta do stack. Desenha uma vez, no final. """
        self.clear_measurement()
        if self.btn_voxel_mode.isChecked(): # Remove os voxels do trabalho anterior
            self.set_voxel_mode(False)
        self.auto_exaggeration = state['exaggeration'] is None
        self.scale_manager.exaggeration = state['exaggeration'] or 1.0

        widgets = (self.interpolCombo, self.threshold_spin, self.invertCheck, self.resolution_spin, self.limit_spin)
        for widget in widgets:
            widget.blockSignals(True)
        self.put_cuts(state['cuts'])
        self.interpolCombo.setCurrentIndex(self.interpolCombo.findData(
            state['interpolation_mode'] if state['interpolation'] else 'none'))
        self.threshold_spin.setValue(state['voxel_threshold'])
        self.invertCheck.setChecked(state.get('voxel_inverted', False))
        self.own_thresholds = dict(state.get('own_thresholds', {}))
        self.resolution_spin.setValue(state['voxel_resolution'])
        self.limit_spin.setValue(state['voxel_limit'])
        for widget in widgets:
            widget.blockSignals(False)

        for axis, spin, combo in (('x', self.scale_x_spin, self.unit_x_combo),
                                  ('y', self.scale_y_spin, self.unit_y_combo)):
            spin.setValue(state['scale'][axis][0])
            combo.setCurrentText(state['scale'][axis][1])

        self.memory = layers or None
        self.framed = False
        self.manager.release()
        self.manager.is_grayscale = False
        self.sync_interpol()
        self.reload_volume()
        if state['voxel_mode'] and self.btn_voxel_mode.isEnabled():
            self.set_voxel_mode(True)
        if camera:
            self.plotter.camera_position = camera
            self.plotter.render()

    def start_measurement(self):
        if self.measurement_tool.measuring:     # Clicar de novo desiste
            self.clear_measurement()
            return
        self.measurement_tool.start_measurement()
        self.show_measurement()

    def clear_measurement(self):
        self.measurement_tool.clear_measurement()
        self.show_measurement()

    def show_measurement(self):
        tool, result = self.measurement_tool, self.measurement_tool.result()
        self.measureValues.setVisible(result is not None)
        self.btn_measure.setChecked(tool.measuring)
        self.btn_clear_measure.setEnabled(tool.measuring or bool(tool.points))
        note = ""
        if result:
            for key, label in self.measureFields.items():
                label.setText(with_unit(*result[key]) if result[key] else "–")
            if not result['total']:
                note = tr("Para somar os três eixos, defina a escala da foto e a unidade das alturas na área Imagens.")
        elif tool.missed:
            note = tr("O clique não pegou o volume. Clique sobre ele.")
        elif tool.measuring:
            note = (tr("Agora, clique no segundo ponto.") if tool.points else
                    tr("Clique em dois pontos do volume. Arrastar continua girando."))
        self.measure_result.setText(note)
        self.measure_result.setVisible(bool(note))
        if note or result:      # O painel rola: o resultado não pode ficar fora da tela
            QTimer.singleShot(0, self, lambda: self.controls_scroll.ensureWidgetVisible(
                self.measure_result if note else self.measureValues))

####### JANELA PRINCIPAL #######


def upgrade_state(state):
    """
    Projetos de antes do exagero separado: o Fator Z misturava a unidade e o exagero.
    O volume abre com a mesma altura de antes na tela.
    """
    depth, volume = state['depth'], state['volume']
    if 'exaggeration' in volume:
        return
    size, unit = volume['scale']['z']
    # A escala de Z só dizia a unidade das alturas quando era 1 dividido pelo Fator Z
    depth['height_unit'] = unit if unit in METERS and abs(size * depth['factor'] - 1) < 0.05 else ""
    scale = ScaleManager()
    scale.set_scale('x', *volume['scale']['x'])
    scale.height_unit = depth['height_unit']
    volume['exaggeration'] = depth['factor'] / scale.pixels_per_height()


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Rec3D")
        self.setWindowIcon(QIcon(os.path.join(os.path.dirname(__file__), 'icon.ico')))
        theme.load_fonts()
        theme.apply(preferences.load()['dark'])
        pointer.watch()
        self.resize(theme.px(1280), theme.px(700))

        self.project_path = None
        self.volume_images = None       # Fotos que o volume está mostrando
        self.volume_layers = None       # Alturas que o volume está mostrando
        self.pores_state = load_phases()
        self.pores_window = None
        self.document_window = None     # Documentação aberta pelo menu Ajuda

        self.layer_panel = LayerPanel()
        self.page_images = ImagesArea(self.layer_panel)
        self.page_volume = VolumeWidget()
        self.start_page = StartPage()

        # Área de trabalho: camadas à esquerda; Imagens, Volume ou Relatório no resto
        self.areas = QStackedWidget()
        self.areas.addWidget(self.page_images)
        self.areas.addWidget(self.page_volume)
        self.page_report = ReportArea(self.page_volume, self.page_images, lambda: self.pores_state, self.project_name,
                                      self.on_volume)
        self.areas.addWidget(self.page_report)
        work = QWidget()
        work_layout = QVBoxLayout(work)
        work_layout.setContentsMargins(0, 0, 0, 0)
        work_layout.setSpacing(0)
        columns = QHBoxLayout()
        columns.addWidget(self.layer_panel)
        columns.addWidget(self.areas, stretch=1)
        work_layout.addLayout(columns, stretch=1)
        work_layout.addWidget(self._build_footer())

        self.screens = QStackedWidget()
        self.screens.addWidget(self.start_page)
        self.screens.addWidget(work)

        central = QWidget()
        layout = QVBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.history = History(self.page_images, self.editable_state, self.restore_editable, self)
        self.history.failed.connect(self.show_message)
        self.menus = Menus(self)
        layout.addWidget(self._build_header())
        layout.addWidget(self.screens, stretch=1)
        self.setCentralWidget(central)

        self.start_page.new_project.connect(self.choose_folder)
        self.start_page.open_project.connect(self.choose_and_open)
        self.start_page.open_example.connect(self.open_example)
        self.start_page.open_recent.connect(self.open_recent)
        self.page_images.folder_opened.connect(self.on_folder_opened)
        self.page_images.images_changed.connect(self.update_footer)
        self.page_images.heights_changed.connect(self.update_footer)
        self.page_images.order_changed.connect(self.on_order_changed)
        self.page_images.position_changed.connect(self.positionLabel.setText)
        self.page_images.message.connect(self.show_message)
        self.page_report.message.connect(self.show_message)
        self.page_images.scale_defined.connect(self.on_scale_defined)
        self.page_images.pixel_size_changed.connect(self.page_volume.rescale_pixels)
        self.page_images.threshold_of = lambda name: self.page_volume.own_thresholds.get(
            name, self.page_volume.threshold_spin.value())
        self.page_volume.scale_changed.connect(self.on_scale_changed)
        self.page_volume.grayscale_requested.connect(self.convert_for_voxels)
        self.page_volume.pores_requested.connect(self.open_pores)

        pointer.apply(self)
        share_all(self, self.page_report)
        self.on_scale_changed()
        self.saved_signature = self.signature()
        self.show_start()
        # Confere se há algo a salvar sem depender de cada botão avisar
        self.saved_timer = QTimer(self, interval=1500)
        self.saved_timer.timeout.connect(self.update_saved)
        self.saved_timer.start()

    ### Construção da tela

    def _build_header(self):
        header = QFrame()
        header.setObjectName('header')
        layout = QGridLayout(header)
        layout.setContentsMargins(theme.px(12), theme.px(7), theme.px(12), theme.px(7))
        layout.setColumnStretch(0, 1)
        layout.setColumnStretch(2, 1)

        left = QHBoxLayout()
        left.setSpacing(theme.px(12))
        self.logo = QLabel()
        self.logo.setPixmap(theme.logo(theme.px(28)))
        left.addWidget(self.logo)
        self.projectLabel = QLabel()
        self.projectLabel.setObjectName('title')
        left.addWidget(self.projectLabel)
        self.savedLabel = QLabel()
        self.savedLabel.setObjectName('muted')
        left.addWidget(self.savedLabel)
        left.addStretch()
        layout.addLayout(left, 0, 0)

        self.nav = QWidget()
        nav = QHBoxLayout(self.nav)
        nav.setContentsMargins(0, 0, 0, 0)
        nav.setSpacing(theme.px(4))
        group = QButtonGroup(self)
        self.imagesButton = QPushButton(tr("Imagens"), clicked=lambda: self.show_area(IMAGES))
        self.volumeButton = QPushButton(tr("Volume"), clicked=lambda: self.show_area(VOLUME))
        self.reportButton = QPushButton(tr("Relatório"), clicked=lambda: self.show_area(REPORT))
        self.area_buttons = self.imagesButton, self.volumeButton, self.reportButton      # Na ordem de self.areas
        for button in self.area_buttons:
            button.setCheckable(True)
            button.setMinimumWidth(theme.px(96))
            group.addButton(button)
            nav.addWidget(button)
        layout.addWidget(self.nav, 0, 1)

        right = QHBoxLayout()
        right.setSpacing(theme.px(8))
        right.addStretch()
        self.saveButton = QPushButton(tr("Salvar projeto"), clicked=lambda: self.save())
        self.saveButton.setObjectName('primary')
        right.addWidget(self.saveButton)
        layout.addLayout(right, 0, 2)
        return header

    def _build_footer(self):
        footer = QFrame()
        footer.setObjectName('footer')
        layout = QHBoxLayout(footer)
        layout.setContentsMargins(theme.px(12), theme.px(6), theme.px(12), theme.px(6))
        layout.setSpacing(theme.px(20))
        self.countLabel, self.heightsLabel, self.alignLabel, self.scaleLabel, self.messageLabel, self.positionLabel = (
            QLabel() for _ in range(6))
        for label in (self.countLabel, self.heightsLabel, self.alignLabel, self.scaleLabel, self.messageLabel):
            layout.addWidget(label)
        layout.addStretch()
        layout.addWidget(self.positionLabel)
        self.message_timer = QTimer(self, interval=6000, singleShot=True)
        self.message_timer.timeout.connect(self.messageLabel.clear)
        return footer

    ### Navegação

    def show_start(self):
        """ A tela inicial não fecha o trabalho: Imagens e Volume continuam como estão. """
        self.start_page.refresh()
        self.screens.setCurrentIndex(0)
        self.update_header()

    def show_area(self, area):
        if area != IMAGES:
            self.update_volume()
        self.screens.setCurrentIndex(1)
        self.areas.setCurrentIndex(area)
        self.layer_panel.setVisible(area != REPORT)
        self.area_buttons[area].setChecked(True)
        self.update_header()
        if area == REPORT:
            self.page_report.enter()

    def on_volume(self, run):
        """ Roda run() com o volume na tela, onde ele pode ser fotografado, e volta à área em que estava. """
        area = self.areas.currentIndex()
        self.show_area(VOLUME)
        QApplication.processEvents()
        try:
            run()
        finally:
            self.show_area(area)

    def update_header(self):
        has_images = bool(self.page_images.names())
        working = self.screens.currentIndex() == 1
        self.nav.setVisible(has_images)
        self.saveButton.setVisible(has_images)
        # Na tela inicial, os botões levam de volta ao trabalho aberto
        for button in self.area_buttons:
            button.group().setExclusive(working)
            if not working:
                button.setChecked(False)
        self.projectLabel.setText((self.project_name() or tr("Sem nome")) if has_images else "")
        self.update_saved()

    def project_name(self):
        folder = self.page_images.selected_dir
        return self.project_path.stem if self.project_path else Path(folder).name if folder else ""

    def update_saved(self):
        if background.is_running():     # As fotos estão no meio de uma mudança
            return
        try:
            photos.check()
        except OSError as error:
            QMessageBox.critical(self, tr("Erro"), tr("Uma foto não pôde ser gravada:\n{error}", error=error))
        current = self.signature()
        self.savedLabel.setText("" if current is None else
                                tr("salvo") if current == self.saved_signature else tr("alterações não salvas"))

    def update_footer(self):
        names, heights = self.page_images.names(), self.page_images.height_values()
        self.countLabel.setText(tr("{n} imagens", n=len(names)))
        self.heightsLabel.setText(tr("{n} de {total} alturas", n=sum(h is not None for h in heights),
                                     total=len(names)))
        self.alignLabel.setText(self.page_images.alignment_summary()[0])
        self.update_saved()

    def show_message(self, text):
        self.messageLabel.setText(f"<b>{text}</b>")
        self.message_timer.start()

    def toggle_theme(self):
        dark = theme.apply(not theme.current.dark).dark
        self.logo.setPixmap(theme.logo(theme.px(28)))
        self.start_page.apply_theme()
        self.page_images.update_theme()
        self.page_volume.update_theme()
        preferences.save(dark=dark)

    def change_language(self, code):
        """ Abre outra janela no idioma escolhido, com o mesmo trabalho, e fecha esta. """
        # Um trabalho em andamento continuaria apontando para a janela antiga
        if code == i18n.current() or background.is_running():
            return
        self.page_images.store_height()
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            apply_language(code)
            preferences.save(language=code)
            # Guardada aqui para a janela nova continuar existindo depois desta função
            self.successor = MainWindow()
            self.successor.take_over(self)
        finally:
            QApplication.restoreOverrideCursor()

    def take_over(self, old):
        """ Continua o trabalho da janela old, que deixa de aparecer. """
        if old.document_window is not None:
            old.document_window.close()
        if old.page_images.names():
            volume = old.page_volume
            if old.pores_window is not None:
                old.pores_window.close()
            row, area = old.layer_panel.row(), old.areas.currentIndex()
            self.restore_state({**copy.deepcopy(old.get_state()), 'camera': volume.get_camera() if volume.framed else None})
            self.page_report.put_state(old.page_report.state, old.page_report.pictures, old.page_report.stamps)
            self.layer_panel.imageList.setCurrentRow(row)
            self.saved_signature = old.saved_signature
            self.set_project_path(old.project_path)
            if old.screens.currentIndex() == 1:
                self.show_area(area)
            self.history.adopt(old.history)
        self.setGeometry(old.geometry())
        self.setWindowState(old.windowState())
        self.show()
        old.saved_timer.stop()
        old.history.timer.stop()
        old.page_volume.voxel_builder.cancel()
        old.page_volume.plotter.close()
        old.page_volume.manager.release()
        old.hide()      # close() perguntaria se quer salvar

    ### Escala e volume

    def on_scale_defined(self, size, unit):
        self.page_volume.set_pixel_size(size, unit)
        self.show_message(tr("Escala de X e Y: {size} {unit}/px", size=significant(size), unit=unit))

    def on_scale_changed(self):
        """ O volume guarda a escala; a área Imagens usa a de X e Y para medir. """
        scale = self.page_volume.scale_manager
        pixel = photo_pixel(scale.scale_x, scale.unit_x, scale.scale_y, scale.unit_y)
        self.page_images.set_pixel(*pixel)
        self.scaleLabel.setText(tr("Sem escala") if pixel[2] == "px" else f"{significant(pixel[0])} {pixel[2]}/px")

    def image_files(self):
        """ Nome e versão das fotos: muda quando alguma é alterada. """
        return [(f.name, photos.stamp(f)) for f in self.page_images.files()]

    def on_order_changed(self):
        """ Uma foto saiu ou mudou de lugar. A lista também aparece com o volume na tela. """
        self.page_volume.clear_measurement()    # Os pontos estavam sobre as fotos de antes
        if self.areas.currentIndex() == VOLUME:
            self.update_volume()

    def convert_for_voxels(self):
        self.page_images.run_grayscale()
        self.update_volume()

    def update_volume(self):
        """ Leva ao volume o que mudou na área Imagens, e só o que mudou. """
        self.page_images.store_height()
        self.page_volume.set_heights(*self.page_images.height_step())
        images, layers = self.image_files(), self.page_images.layers()
        if not images or (images == self.volume_images and layers == self.volume_layers):
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        self.page_volume.photo_names = self.page_images.names()
        try:
            if images != self.volume_images:
                self.page_volume.memory = layers
                self.page_volume.reload_volume()
            else:
                self.page_volume.receive_geometry_data(layers)
        finally:
            QApplication.restoreOverrideCursor()
        self.volume_images, self.volume_layers = images, layers

    ### Desfazer

    def editable_state(self):
        volume = self.page_volume
        return {**self.page_images.get_editable_state(), 'scale': [
            volume.scale_x_spin.value(), volume.unit_x_combo.currentText(),
            volume.scale_y_spin.value(), volume.unit_y_combo.currentText()]}

    def restore_editable(self, state, photo):
        """ As fotos de state já devem estar na pasta de trabalho. """
        self.page_images.set_editable_state(state, photo)
        volume, (x, unit_x, y, unit_y) = self.page_volume, state['scale']
        for spin, combo, size, unit in ((volume.scale_x_spin, volume.unit_x_combo, x, unit_x),
                                        (volume.scale_y_spin, volume.unit_y_combo, y, unit_y)):
            spin.setValue(size)
            combo.setCurrentText(unit)
        volume.clear_measurement()
        if self.areas.currentIndex() != IMAGES:
            self.show_area(self.areas.currentIndex())

    def note_changes(self):
        """ Põe na história o que foi digitado e ainda não gravado, para ser a última mudança. """
        self.page_images.store_height()
        self.page_images.store_values()
        self.history.check()

    def undo(self, redo=False):
        images = self.page_images
        self.note_changes()
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            if images.view.tool == CROP:    # Está mostrando as fotos inteiras, que podem mudar
                images.set_tool(SELECT)
            label = self.history.redo() if redo else self.history.undo()
        except Exception as error:
            QMessageBox.critical(self, tr("Erro"), tr("Não foi possível desfazer ou refazer:\n{error}", error=error))
            return
        finally:
            QApplication.restoreOverrideCursor()
        if label:
            self.show_message(tr("Refeito: {change}", change=tr(label)) if redo else
                              tr("Desfeito: {change}", change=tr(label)))

    ### Poros e exportação

    def open_pores(self):
        self.show_area(VOLUME)
        if self.pores_window is None or not self.pores_window.isVisible():
            self.pores_window = PoresWindow(self.page_volume, self.page_images, self.pores_state,
                                            self.update_volume, self)
        self.pores_window.show()
        self.pores_window.raise_()
        self.pores_window.activateWindow()

    def set_pores_state(self, state=None):
        """ Outro trabalho: a janela dos poros mostrava o anterior. """
        if self.pores_window is not None:
            self.pores_window.close()
            self.pores_window = None
        self.pores_state = load_phases(state)

    def open_export(self):
        self.show_area(VOLUME)
        ExportDialog(self.page_volume, self.page_images, self).exec()

    ### Projeto

    def get_state(self):
        return {
            'import': self.page_images.get_state(),
            'depth': {**self.page_images.get_depth_state(), 'factor': self.page_volume.height_pixels()},
            'volume': self.page_volume.get_state(),
            'pores': self.pores_state,
            'report': self.page_report.state,
        }

    def signature(self):
        """ Resumo do trabalho atual, para saber se há algo que não foi salvo. """
        files, state = self.image_files(), self.get_state()
        # Dependem do exagero automático, que só é calculado ao abrir o Volume. Olhar não é mudança
        del state['depth']['factor'], state['volume']['scale']['z']
        return json.dumps([state, files]) if files else None

    def set_project_path(self, path):
        self.project_path = Path(path) if path else None
        self.setWindowTitle(f"Rec3D - {self.project_path.name}" if path else "Rec3D")
        self.update_header()

    def choose_folder(self):
        if not self.confirm_discard():
            return
        folder = QFileDialog.getExistingDirectory(self, tr("Pasta com as fotos das camadas"))
        if folder:
            self.page_images.open_folder(folder)

    def open_example(self):
        if self.confirm_discard():
            self.page_images.open_folder(Path.home() / "Documents" / "Rec3D" / "example_stack")

    def on_folder_opened(self, _):
        # Outra pasta é outro trabalho: Salvar não pode sobrescrever o projeto aberto
        self.page_volume.framed = False
        self.page_volume.own_thresholds = {}    # Os nomes das fotos podem se repetir
        self.set_pores_state()
        self.page_report.reset()
        self.history.clear()
        self.set_project_path(None)
        self.show_area(IMAGES)

    def save(self):
        """ Salva no projeto aberto. Retorna True se o arquivo foi gravado. """
        if self.project_path is None:
            return self.save_as()
        return self.write_project(self.project_path)

    def save_as(self):
        folder = self.page_images.selected_dir
        suggestion = self.project_path or (f"{Path(folder).name}.rec3d" if folder else tr("projeto.rec3d"))
        path, _ = QFileDialog.getSaveFileName(
            self, tr("Salvar projeto"), str(suggestion), tr("Projeto Rec3D (*.rec3d)"))
        if not path:
            return False
        if not path.lower().endswith(".rec3d"):
            path += ".rec3d"
            if Path(path).exists() and QMessageBox.question(
                    self, tr("Salvar projeto"), tr("{name} já existe. Substituir?", name=Path(path).name)) != QMessageBox.Yes:
                return False
        return self.write_project(path)

    def write_project(self, path):
        images = self.page_images
        images.store_height()
        if not images.names():
            QMessageBox.information(self, tr("Salvar projeto"), tr("Abra as imagens antes de salvar."))
            return False
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            state = self.get_state()
            state['program'] = VERSION      # Só um registro, para saber como os números foram obtidos
            state['camera'] = self.page_volume.get_camera() if self.page_volume.manager.volume is not None else None
            state['report_pictures'] = self.page_report.saved_pictures()
            # Números das três telas antigas, para o arquivo abrir em qualquer versão
            state['page'] = 2 if self.areas.currentIndex() == VOLUME else 0
            background.run(lambda progress: save_project(
                path, state, images.stack_dir, images.backup_dir, images.uncropped_dir, images.untreated_dir),
                           self, tr("Salvando o projeto…"))
        except Exception as e:
            QApplication.restoreOverrideCursor()
            QMessageBox.critical(self, tr("Erro"), tr("O projeto não foi salvo:\n{error}", error=e))
            return False
        QApplication.restoreOverrideCursor()
        self.saved_signature = self.signature()
        self.set_project_path(path)
        self.remember_project()
        self.show_message(tr("Projeto salvo"))
        return True

    def remember_project(self):
        """ Põe o projeto atual nos recentes da tela inicial. """
        files, heights = self.page_images.files(), self.page_images.height_values()
        filled = sum(h is not None for h in heights)
        info = {'images': len(files), 'heights': filled}
        preferences.add_recent(self.project_path, info, encode_thumbnail(read_thumbnails(files[:1], 128, 96)[0]))

    def choose_and_open(self):
        if not self.confirm_discard():
            return
        path, _ = QFileDialog.getOpenFileName(self, tr("Abrir projeto"), "", tr("Projeto Rec3D (*.rec3d)"))
        if path:
            self.open_project(path)

    def open_recent(self, path):
        if not Path(path).exists():
            QMessageBox.warning(self, tr("Abrir projeto"), tr("O arquivo não está mais neste lugar:\n{path}", path=path))
            preferences.remove_recent(path)
            self.start_page.refresh()
        elif self.confirm_discard():
            self.open_project(path)

    def open_project(self, path):
        images = self.page_images
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            state = background.run(lambda progress: load_project(
                path, images.stack_dir, images.backup_dir, images.uncropped_dir, images.untreated_dir),
                                   self, tr("Abrindo o projeto…"))
            upgrade_state(state)
            self.restore_state(state)
        except Exception as e:
            QApplication.restoreOverrideCursor()
            message = str(e) if isinstance(e, ProjectError) else tr("Falha ao abrir o projeto:\n{error}", error=e)
            QMessageBox.critical(self, tr("Erro"), message)
            return False
        QApplication.restoreOverrideCursor()
        self.history.clear()
        self.saved_signature = self.signature()
        self.set_project_path(path)
        self.remember_project()
        self.show_area(VOLUME if state['page'] == 2 else IMAGES)
        return True

    def restore_state(self, state):
        """ Mostra o trabalho guardado em state. As fotos dele já devem estar na pasta de trabalho. """
        images = self.page_images
        images.set_state(state['import'], state['depth'])
        # As alturas calculadas a partir de medidas na foto dependem da escala
        scale = state['volume']['scale']
        images.set_pixel(*photo_pixel(*scale['x'], *scale['y']))
        self.page_volume.set_heights(*images.height_step())
        self.volume_images, self.volume_layers = self.image_files(), images.layers()
        self.page_volume.photo_names = images.names()
        self.page_volume.set_state(state['volume'], self.volume_layers, state['camera'])
        self.set_pores_state(state.get('pores'))
        self.page_report.put_state(state.get('report') or preferences.load().get('report'))
        self.page_report.load_pictures(state.get('report_pictures'))

    def confirm_discard(self):
        """ Oferece salvar o trabalho atual. Retorna False se o usuário cancelar. """
        self.page_images.store_height()
        current = self.signature()
        if current is None or current == self.saved_signature:
            return True
        answer = QMessageBox.question(
            self, tr("Trabalho não salvo"), tr("Salvar o projeto antes de continuar?"),
            QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel, QMessageBox.Save)
        if answer == QMessageBox.Save:
            return self.save()
        return answer == QMessageBox.Discard

    def closeEvent(self, event):
        # As pastas de trabalho são limpas quando o programa abre de novo
        if background.is_running():
            event.ignore()
        elif self.confirm_discard():
            event.accept()
            self.history.timer.stop()
            self.history.clear()    # Pode ocupar muito espaço em disco
        else:
            event.ignore()


if __name__ == "__main__":

    basedir = os.path.dirname(__file__)
    icon_path = os.path.join(basedir, 'icon.ico')

    # --- NOVO: Truque para o ícone aparecer na Barra de Tarefas do Windows ---
    try:
        # Define um ID único para o app. Pode ser qualquer string no formato 'empresa.produto.subproduto.versao'
        myappid = 'zoehler.rec3d.visualizer.2.1' 
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(myappid)
    except (ImportError, AttributeError):
        pass # Se não for Windows, ignora
    # -----------------------------------------------------------------------

    startup()

    app = QApplication(sys.argv)
    apply_language(i18n.choose(preferences.load()['language'], QLocale.system().name()))

    if not os.path.exists(icon_path):
        print(f"ERRO: Ícone não encontrado no caminho: {icon_path}")
    else:
        # Define o ícone no App E na Janela explicitamente
        app_icon = QIcon(icon_path)
        app.setWindowIcon(app_icon)

    window = MainWindow()

    window.setWindowIcon(QIcon(icon_path))

    window.show()
    sys.exit(app.exec())
