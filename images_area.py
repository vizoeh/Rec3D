"""Área Imagens: a foto grande no centro e, à direita, o que vale para todas ou só para uma."""
import dataclasses
import shutil
from pathlib import Path

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (QApplication, QButtonGroup, QComboBox, QDialog, QDoubleSpinBox, QFileDialog, QFrame,
                               QHBoxLayout, QLabel, QLineEdit, QMenu, QMessageBox,
                               QScrollArea, QSlider, QStackedWidget, QVBoxLayout, QWidget)

import background
import photo_import
import photos
import theme
import workspace
from alignment import (ZOOM_LIMIT, Alignment, AlignmentCancelled, apply_alignment, common_area, compute_alignment, list_images,
                       read_gray8)
from alignment_dialog import MANUAL, STAY, AlignmentDialog, ManualAlignmentDialog
from depth_processing import DEFAULT_STRATEGY, calculate, is_ambiguous, load_csv_data, sampling, save_csv_data, thicknesses
from dialogs import UNITS, GifExportDialog, ScaleDialog
from formatting import number, parse_height, significant
from formula_heights import FormulaHeightsMixin
from i18n import mark, tr
from image_processing import (apply_downsampling, apply_grayscale, cut_photos, describe_stack, inside, is_grayscale)
from panel import PanelMixin
from photo_view import CROP, MEASURE, SCALE, SELECT, PhotoView
from scale import METERS
from scale_bar import find_scale_bar
from treatment_list import TreatmentListMixin
from treatments import Recipe, apply_recipe, freeze_reference, scaled

NEEDS_REVIEW = ("Conferir", "Não encaixou")


def height_warnings(values):
    """
    Avisos por foto. Só valem depois que alguma altura foi preenchida.
    A espessura é a diferença entre alturas: uma que inverte o sentido das outras a deixa errada.
    """
    warnings = [None] * len(values)
    known = [(i, v) for i, v in enumerate(values) if v is not None]
    if not known:
        return warnings
    direction = np.sign(known[-1][1] - known[0][1])
    for i, value in enumerate(values):
        if value is None:
            warnings[i] = tr("Falta a altura: o volume usa um valor entre as vizinhas")
    for (_, before), (i, value) in zip(known, known[1:]):
        if value == before:
            warnings[i] = tr("Mesma altura da imagem anterior")
        elif np.sign(value - before) == -direction:
            warnings[i] = tr("A altura inverte o sentido das outras")
    return warnings


def fill_missing(values):
    """Alturas para o volume: onde falta uma, usa o valor proporcional entre as vizinhas preenchidas."""
    known = [i for i, v in enumerate(values) if v is not None]
    if not known:
        return [0.0] * len(values)
    return [float(v) for v in np.interp(range(len(values)), known, [values[i] for i in known])]


def clear_folder(folder):
    for file in folder.iterdir():
        if file.is_file():
            file.unlink()


def copy_photos(source, target, progress=None):
    """Troca as fotos de target pelas de source, que continuam lá."""
    photos.flush()      # Uma gravação atrasada cairia por cima da cópia
    clear_folder(target)
    files = [f for f in source.iterdir() if f.is_file()]
    for i, file in enumerate(files, 1):
        shutil.copy2(file, target / file.name)
        if progress:
            progress(i, len(files))


def translation(x, y):
    return np.array([[1, 0, x], [0, 1, y], [0, 0, 1]], float)


class ImagesArea(FormulaHeightsMixin, TreatmentListMixin, PanelMixin, QWidget):
    clear_folder, copy_photos = staticmethod(clear_folder), staticmethod(copy_photos)

    folder_opened = Signal(str)
    images_changed = Signal()               # As fotos ou a quantidade delas mudaram
    heights_changed = Signal()
    order_changed = Signal()                # Uma foto foi apagada ou mudou de lugar
    scale_defined = Signal(float, str)      # Tamanho do pixel atual e unidade
    pixel_size_changed = Signal(float)      # Quantas vezes o pixel ficou maior
    position_changed = Signal(str)          # Posição do mouse, já escrita por extenso
    message = Signal(str)                   # Aviso rápido, sem interromper

    def __init__(self, layers):
        """layers: o LayerPanel da janela, que também aparece na área Volume."""
        super().__init__()
        self.stack_dir = workspace.root() / "image_stack"
        self.backup_dir = workspace.root() / "backup"
        self.uncropped_dir = workspace.root() / "uncropped"
        self.untreated_dir = workspace.root() / "untreated"
        self.temp_dir = workspace.root() / "temp"
        self.assets_dir = workspace.base() / "assets"
        self.layer_panel = layers
        self.imageList = layers.imageList
        self.selected_dir = None

        # Tamanho das imagens em relação às originais (0.5 depois de um downsampling de 50%)
        self.resample = 1.0
        self.backup_resample = 1.0

        # Recorte (x, y, largura, altura) em px de uncropped_dir, ou None. Enquanto existe, os
        # tratamentos são feitos nas fotos inteiras e stack_dir recebe a parte recortada delas
        self.crop = None
        self.backup_crop = None

        self.init_treatments()
        self.history = None     # undo.History da janela, se houver uma

        # Nomes na ordem escolhida, ou vazia quando a ordem é a dos nomes
        self.order = []
        photos.set_order([])

        # Tudo por nome de arquivo. Pode haver nomes de fotos apagadas: use names() para percorrer
        self.heights = {}           # Texto digitado
        self.measurements = {}      # Linhas [x0, y0, x1, y1] em px da foto original
        self.frames = {}            # Matriz 3x3 que leva a foto original à atual
        self.backup_frames = {}
        self.alignment = {}         # Resultado do alinhamento de cada foto
        self.correct_zoom = True    # Se o alinhamento iguala a ampliação das fotos: a última escolha
        self.backup_alignment = {}

        self.pixel = (1.0, 1.0, "px")
        self.init_formulas()

        self.setup_ui()
        self.imageList.itemDoubleClicked.connect(lambda _: self.show_image_tab())
        layers.selected.connect(self.show_layer)
        self._build_photo_menu()
        layers.menu_requested.connect(self.open_photo_menu)
        self.view.menu_requested.connect(self.open_photo_menu)
        self.refresh_display()

    # Construção da tela

    def setup_ui(self):
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        centre = QVBoxLayout()
        centre.setSpacing(0)
        centre.addWidget(self._build_tools())
        centre.addWidget(self._build_scale_options())
        centre.addWidget(self._build_crop_options())
        centre.addWidget(self._build_overlay_options())
        self.view = PhotoView()
        self.view.format_line = self.format_line
        self.view.wheel_steps = True
        self.view.photo_stepped.connect(self.step_photo)
        self.view.cursor_moved.connect(self.show_position)
        self.view.line_drawn.connect(self.add_measurement)
        self.view.bar_changed.connect(self.update_scale_options)
        self.view.crop_changed.connect(self.update_crop_options)
        centre.addWidget(self.view, stretch=1)
        layout.addLayout(centre, stretch=1)
        layout.addWidget(self._build_panel())
        self.set_tool(SELECT)

    def _strip(self, name):
        frame = QFrame()
        frame.setObjectName(name)
        row = QHBoxLayout(frame)
        row.setContentsMargins(theme.px(12), theme.px(6), theme.px(12), theme.px(6))
        row.setSpacing(theme.px(8))
        return frame, row

    def _build_tools(self):
        self.tools, row = self._strip('tools')
        self.tool_buttons = {}
        group = QButtonGroup(self)
        for tool, text, tip in (
            (SELECT, tr("Mover"), tr("Arraste para mover a foto. A roda do mouse troca de foto, e Ctrl + roda dá zoom.")),
            (SCALE, tr("Escala"), tr("Define o tamanho do pixel pela barra gravada na foto.")),
            (MEASURE, tr("Medir"), tr("Arraste sobre a foto para medir uma distância.")),
            (CROP, tr("Recorte"), tr("Desenha a área que será mantida em todas as imagens. Depois, volte aqui para ajustar.")),
        ):
            button = self._button(text, lambda tool=tool: self.set_tool(tool), tip)
            button.setCheckable(True)
            group.addButton(button)
            self.tool_buttons[tool] = button
            row.addWidget(button)
        row.addStretch()
        self.overlayButton = self._button(
            tr("Sobrepor anterior"), self.update_overlay,
            tr("Mostra a imagem anterior por cima desta, para conferir o alinhamento."))
        self.overlayButton.setCheckable(True)
        row.addWidget(self.overlayButton)
        self.fitButton = self._button(tr("Ajustar à tela"), lambda: self.view.fit())
        row.addWidget(self.fitButton)
        self.actualButton = self._button("100%", lambda: self.view.zoom_actual(), tr("Um px da foto em cada px da tela"))
        row.addWidget(self.actualButton)
        return self.tools

    def _build_scale_options(self):
        self.scale_options, row = self._strip('toolOptions')
        self.barLabel = QLabel()
        row.addWidget(self.barLabel)
        self.barValue = QDoubleSpinBox()
        self.barValue.setRange(0, 1000000)
        self.barValue.setDecimals(3)
        self.barValue.setToolTip(tr("Valor escrito na barra"))
        self.barValue.setFixedWidth(theme.px(100))
        self.barValue.valueChanged.connect(self.update_scale_options)
        row.addWidget(self.barValue)
        self.barUnit = QComboBox()
        self.barUnit.addItems(UNITS[1:])
        self.barUnit.setCurrentText("μm")
        self.barUnit.currentTextChanged.connect(self.update_scale_options)
        row.addWidget(self.barUnit)
        self.barResult = QLabel()
        row.addWidget(self.barResult)
        row.addStretch()
        self.otherPhotoButton = self._button(
            tr("Outra foto…"), self.open_scale_dialog,
            tr("Use quando a barra foi cortada das imagens do stack."))
        row.addWidget(self.otherPhotoButton)
        row.addWidget(self._button(tr("Cancelar"), lambda: self.set_tool(SELECT)))
        self.scaleApply = self._button(tr("Aplicar"), self.apply_scale, name='primary')
        row.addWidget(self.scaleApply)
        return self.scale_options

    def _build_crop_options(self):
        self.crop_options, row = self._strip('toolOptions')
        self.cropLabel = QLabel()
        row.addWidget(self.cropLabel)
        row.addStretch()
        self.cropWhole = self._button(tr("Foto inteira"), self.select_whole, tr("Marca a foto toda, sem recorte."))
        row.addWidget(self.cropWhole)
        row.addWidget(self._button(tr("Cancelar"), lambda: self.set_tool(SELECT)))
        self.cropApply = self._button(tr("Recortar todas"), self.apply_crop, name='primary')
        row.addWidget(self.cropApply)
        return self.crop_options

    def _build_overlay_options(self):
        self.overlay_options, row = self._strip('toolOptions')
        self.overlayMode = QComboBox()
        self.overlayMode.addItem(tr("Transparência"), False)
        self.overlayMode.addItem(tr("Diferença"), True)
        self.overlayMode.setToolTip(tr("Diferença: o que é igual nas duas fica preto, e o que mudou fica claro."))
        self.overlayMode.currentIndexChanged.connect(self.update_overlay)
        row.addWidget(self.overlayMode)
        self.previousLabel, self.actualLabel = QLabel(), QLabel()
        row.addWidget(self.previousLabel)
        self.overlaySlider = QSlider(Qt.Horizontal)
        self.overlaySlider.setRange(0, 100)
        self.overlaySlider.setValue(50)
        self.overlaySlider.setMinimumWidth(theme.px(120))
        self.overlaySlider.setToolTip(tr("Arraste de um lado para o outro. Se nada se mexer, as duas estão alinhadas."))
        self.overlaySlider.valueChanged.connect(self.update_overlay)
        row.addWidget(self.overlaySlider, stretch=1)
        row.addWidget(self.actualLabel)
        row.addStretch()
        self.overlay_options.hide()
        return self.overlay_options

    def _build_panel(self):
        panel = QFrame()
        panel.setObjectName('panel')
        panel.setFixedWidth(theme.px(312))
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        tabs = QFrame()
        tabs.setObjectName('tabs')
        row = QHBoxLayout(tabs)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        self.pages = QStackedWidget()
        self.stackTab = self._button(tr("Todas as imagens"), lambda: self.pages.setCurrentIndex(0))
        self.imageTab = self._button(tr("Imagem"), lambda: self.pages.setCurrentIndex(1))
        group = QButtonGroup(self)
        self.valuesTab = self._button(tr("Valores"), lambda: self.pages.setCurrentIndex(2),
                                      tr("Resultados de funções nesta foto, com nome."))
        for button in (self.stackTab, self.imageTab, self.valuesTab):
            button.setCheckable(True)
            group.addButton(button)
            row.addWidget(button, stretch=1)
        self.stackTab.setChecked(True)
        layout.addWidget(tabs)

        for build in (self._build_stack_page, self._build_image_page, self.build_values_page):
            page = QWidget()
            page.setObjectName('panelBody')
            column = QVBoxLayout(page)
            column.setContentsMargins(0, 0, 0, 0)
            column.setSpacing(0)
            build(column)
            column.addStretch()
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            scroll.setWidget(page)
            self.pages.addWidget(scroll)
        layout.addWidget(self.pages)
        return panel

    def _build_stack_page(self, column):
        section = self._section(column, tr("Escala"))
        self.scaleValue = self._value(section, tr("Tamanho do pixel"))
        self.scaleButton = self._button(tr("Ler a barra da foto"), lambda: self.set_tool(SCALE))
        section.addWidget(self.scaleButton)

        section = self._section(column, tr("Tratamento"))
        self.grayscaleButton = self._button(
            tr("Escala de cinza"), self.run_grayscale,
            tr("Converte todas as imagens para 1 canal. Ocupa 3 vezes menos memória e libera o modo voxel.\n"
            "Só Voltar às originais traz as cores de volta."))
        section.addWidget(self.grayscaleButton)
        self.stepBox, self.stepNote, self.addStepButton = self.build_step_list(section, single=False)
        self.stepNote.linkActivated.connect(self.select_image)
        self.downsample_50Button = self._button("50%", lambda: self.downsample(0.5), tr("Reduz largura e altura à metade."))
        self.downsample_25Button = self._button("25%", lambda: self.downsample(0.25), tr("Reduz largura e altura a um quarto."))
        self._row(section, tr("Reduzir tamanho"), self.downsample_50Button, self.downsample_25Button)
        self.restoreButton = self._button(
            tr("Desfazer redução"), self.restoreBackup,
            tr("Volta as imagens ao que eram antes da primeira redução.\nO que foi feito depois dela também é desfeito, exceto a escala de cinza."))
        self.reloadButton = self._button(
            tr("Voltar às originais"), self.reload_originals,
            tr("Copia de novo as fotos da pasta de origem e descarta todo o tratamento.\n"
               "As fotos apagadas do projeto também voltam."))
        self.uncropButton = self._button(
            tr("Desfazer recorte"), self.undo_crop,
            tr("Volta à foto inteira e mantém os outros tratamentos.\nPara mudar o tamanho do recorte, use Recorte, acima da foto."))
        section.addWidget(self.uncropButton)
        section.addWidget(self.restoreButton)
        section.addWidget(self.reloadButton)
        self.infoLabel = self._note(section)

        section = self._section(column, tr("Alinhamento"))
        self.alignButton = self._button(
            tr("Alinhar automaticamente…"), self.run_alignment,
            tr("Corrige deslocamento, rotação e pequenas diferenças de ampliação.\nMostra o resultado antes de aplicar."))
        section.addWidget(self.alignButton)
        self.alignLabel = self._note(section)
        self.alignLabel.linkActivated.connect(self.select_image)

        section = self._section(column, tr("Alturas"))
        self.build_formula_choice(section)
        self.uniformSpinbox = QDoubleSpinBox()
        self.uniformSpinbox.setDecimals(3)
        self.uniformSpinbox.setRange(0.001, 100000)
        self.uniformSpinbox.setValue(1)
        self.uniformSpinbox.setMinimumWidth(theme.px(70))
        self.uniformSpinbox.setToolTip(tr("Distância entre uma imagem e a seguinte."))
        self.uniformButton = self._button(
            tr("Preencher"), self.fill_uniform, tr("Substitui a altura de todas as imagens: 0, 1 passo, 2 passos..."))
        self._row(section, tr("Passo igual"), self.uniformSpinbox, self.uniformButton)
        self.combo_strategy = QComboBox()
        # Pode ficar mais estreito que o texto: em alguns idiomas, ele não cabe no painel
        self.combo_strategy.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.combo_strategy.setMinimumContentsLength(10)
        for text, key in ((tr("Até a seguinte"), "troughNext"), (tr("Média central"), "centerAvg"),
                          (tr("Até a anterior"), "troughPrevious")):
            self.combo_strategy.addItem(text, key)
        self.reset_strategy()
        self.combo_strategy.currentIndexChanged.connect(self.on_heights_changed)
        self._row(section, tr("Cada foto vai"), self.combo_strategy)
        self.unitCombo = QComboBox()
        self.unitCombo.addItem(tr("não definida"), "")
        for unit in METERS:
            self.unitCombo.addItem(unit, unit)
        self.unitCombo.setToolTip(tr("Unidade dos valores digitados. Com ela e a escala da foto, o volume sai na\n"
                                     "proporção real e as medidas em Z também."))
        self.unitCombo.currentIndexChanged.connect(self.choose_unit)
        self._row(section, tr("Unidade"), self.unitCombo)
        self.heightsLabel = self._note(section)

    def _build_image_page(self, column):
        section = self._section(column, tr("Altura"))
        self.heightEdit = QLineEdit()
        self.heightEdit.setAlignment(Qt.AlignRight)
        self.heightEdit.setPlaceholderText(tr("sem altura"))
        self.heightEdit.setToolTip(tr("Enter grava e passa para a próxima imagem."))
        self.heightEdit.editingFinished.connect(self.store_height)
        self.heightEdit.returnPressed.connect(self.next_height)
        self._row(section, tr("Altura desta imagem"), self.heightEdit)
        self.removedValue = self._value(section, tr("Diferença da anterior"))
        self.thicknessValue = self._value(section, tr("Espessura no volume"))
        self.heightNote = self._note(section, 'warning')
        self.build_measure_section(column)

        section = self._section(column, tr("Tratamento desta imagem"))
        self.photoStepBox, self.photoStepNote, self.addPhotoStepButton = self.build_step_list(section, single=True)

        section = self._section(column, tr("Alinhamento desta imagem"))
        self.alignNote = self._note(section)
        self.alignValues = QWidget()
        rows = QVBoxLayout(self.alignValues)
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(theme.px(7))
        self.alignFields = [self._value(rows, text) for text in (
            tr("Situação"), tr("Deslocamento X e Y"), tr("Rotação"), tr("Ampliação"), tr("Regiões em comum"))]
        section.addWidget(self.alignValues)
        self.adjustButton = self._button(
            tr("Ajustar à mão…"), self.adjust_alignment,
            tr("Move, gira ou encaixa por pontos esta foto sobre a anterior."))
        section.addWidget(self.adjustButton)

    # Ordem das fotos e fotos apagadas

    def _build_photo_menu(self):
        self.photoMenu = QMenu(self)
        self.photo_actions = {}
        for key, text, shortcut, slot in (
            ('previous', tr("Trocar com a anterior"), "Alt+Up", lambda: self.move_current(self.layer_panel.row() - 1)),
            ('next', tr("Trocar com a seguinte"), "Alt+Down", lambda: self.move_current(self.layer_panel.row() + 1)),
            ('first', tr("Mover para o início"), None, lambda: self.move_current(0)),
            ('last', tr("Mover para o fim"), None, lambda: self.move_current(self.imageList.count() - 1)),
            ('sort', tr("Voltar à ordem dos nomes"), None, self.sort_by_name),
            ('delete', tr("Apagar do projeto…"), "Del", self.ask_delete),
        ):
            if key in ('sort', 'delete'):
                self.photoMenu.addSeparator()
            action = self.photoMenu.addAction(text)
            action.triggered.connect(lambda _, run=slot: run())
            if shortcut:    # Só com a lista em foco: Del também apaga texto nos campos
                action.setShortcut(QKeySequence(shortcut))
                action.setShortcutContext(Qt.WidgetShortcut)
                self.imageList.addAction(action)
            self.photo_actions[key] = action

    def open_photo_menu(self, position):
        if self.names():
            self.update_photo_menu()
            self.photoMenu.popup(position)

    def update_photo_menu(self):
        row, count, actions = self.layer_panel.row(), self.imageList.count(), self.photo_actions
        for key in ('previous', 'first'):
            actions[key].setEnabled(row > 0)
        for key in ('next', 'last'):
            actions[key].setEnabled(row < count - 1)
        actions['sort'].setEnabled(bool(self.order))
        actions['delete'].setEnabled(count > 1)

    def step_photo(self, step):
        """A roda do mouse sobre a foto: vai para a seguinte ou a anterior."""
        if self.names():
            self.imageList.setCurrentRow(min(max(self.layer_panel.row() + step, 0), self.imageList.count() - 1))

    def set_order(self, names):
        """Guarda a ordem das fotos e a usa no programa todo: volume, alinhamento, GIF e exportações."""
        names = list(names)
        self.order = [] if names == sorted(names, key=photos.natural_key) else names
        photos.set_order(self.order)

    def move_current(self, target):
        if self.names() and 0 <= target < self.imageList.count():
            self.move_photo(self.current_name(), target)

    def move_photo(self, name, target):
        """Leva a foto para a posição target. Altura, medidas e alinhamento são por nome e vão junto."""
        names = self.names()
        row = names.index(name)
        if row == target:
            return
        self.store_height()
        names.insert(target, names.pop(row))
        self.set_order(names)
        self.layer_panel.move_row(row, target)
        self._after_reorder()
        self.message.emit(tr("Imagem {name} agora é a {n}ª. A altura foi junto.", name=Path(name).stem, n=target + 1))

    def sort_by_name(self):
        name = self.current_name()
        self.store_height()
        self.set_order([])
        self.refresh_display()
        self.imageList.setCurrentRow(self.names().index(name))
        self._after_reorder()

    def _after_reorder(self):
        self.update_details()
        self.update_overlay()       # A imagem anterior pode ser outra
        self.images_changed.emit()
        self.order_changed.emit()

    def ask_delete(self):
        name = self.current_name()
        if name is None or self.imageList.count() < 2:
            return
        answer = QMessageBox.question(self, tr("Apagar do projeto"), tr(
            "Apagar a imagem {name} deste projeto?\n\nO arquivo na sua pasta não é apagado. Para trazer a imagem de "
            "volta, use Editar > Desfazer (Ctrl+Z).", name=name),
            QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel)
        if answer == QMessageBox.Yes:
            self.delete_photo(name)

    def delete_photo(self, name):
        """
        Tira a foto do projeto. A original, na pasta de origem, continua lá. A altura e as medidas
        ficam guardadas, para quando ela voltar por Voltar às originais.
        """
        self.store_height()
        self.set_tool(SELECT)

        steps = []

        def delete(progress):
            steps.extend(freeze_reference(self.steps, name, self.recipe()))
            photos.flush()      # Uma gravação atrasada traria a foto de volta
            for folder in (self.stack_dir, self.backup_dir, self.uncropped_dir, self.untreated_dir):
                (folder / name).unlink(missing_ok=True)

        def finish():
            self.steps = steps
            for values in (self.frames, self.backup_frames, self.alignment, self.backup_alignment, self.edges,
                           self.backup_edges):
                values.pop(name, None)
            self.set_order(n for n in self.names() if n != name)

        if self.work(mark("Falha ao apagar a imagem"), delete, finish):
            self.order_changed.emit()
            self.message.emit(tr("Imagem {name} apagada do projeto", name=Path(name).stem))

    # Fotos de trabalho

    def files(self):
        return list_images(self.stack_dir) if self.stack_dir.exists() else []

    def names(self):
        return [Path(p).name for p in self.layer_panel.paths()]

    def current_path(self):
        paths = self.layer_panel.paths()
        return Path(paths[self.layer_panel.row()]) if paths else None

    def current_name(self):
        path = self.current_path()
        return path.name if path else None

    def select_image(self, name):
        if name in self.names():
            self.imageList.setCurrentRow(self.names().index(name))
            self.show_image_tab()

    def show_image_tab(self):
        self.imageTab.setChecked(True)
        self.pages.setCurrentIndex(1)

    def reset_strategy(self):
        """Volta ao modo de altura dos projetos novos. Os salvos trazem o seu em set_state."""
        self.combo_strategy.blockSignals(True)
        self.combo_strategy.setCurrentIndex(self.combo_strategy.findData(DEFAULT_STRATEGY))
        self.combo_strategy.blockSignals(False)

    def open_folder(self, folder):
        """Começa outro trabalho com as fotos da pasta. Devolve False se não havia nenhuma."""
        folder = Path(folder)
        if not folder.is_dir() or not any(photo_import.is_readable(f) for f in list_images(folder)):
            QMessageBox.warning(self, tr("Novo projeto"), tr(
                "Não há fotos nesta pasta:\n{folder}\n\nSão aceitos os formatos PNG, JPG, BMP e TIFF.", folder=folder))
            return False
        # A mesma pasta de novo (com fotos a mais, por exemplo) não perde o que já foi preenchido
        if self.selected_dir is None or Path(self.selected_dir) != folder:
            self.heightEdit.setProperty('name', None)   # O texto no campo é do trabalho anterior
            self.heights, self.measurements, self.photo_values = {}, {}, {}
            self.values = [v for v in self.values if v.photo is None]
            self.set_order([])
            self.reset_strategy()
            self.imageList.setCurrentRow(0)
        self.selected_dir = str(folder)
        history, self.history = self.history, None      # O trabalho anterior não precisa ser guardado
        try:
            self.reload_originals()
        finally:
            self.history = history
        self.set_tool(SELECT)
        self.folder_opened.emit(str(folder))
        return True

    def reload_originals(self):
        source = Path(self.selected_dir)
        if not source.is_dir():
            QMessageBox.warning(self, tr("Atenção"), tr("A pasta não existe mais:\n{folder}", folder=source))
            return
        self.set_tool(SELECT)
        found = None

        def copy(progress):
            nonlocal found
            photos.flush()      # Uma gravação atrasada cairia por cima das fotos originais
            for folder in (self.stack_dir, self.backup_dir, self.uncropped_dir, self.untreated_dir):
                clear_folder(folder)
            found = photo_import.copy_in(list_images(source), self.stack_dir, progress)

        def finish():
            self.set_resample(1.0)
            self.crop = self.backup_crop = None
            self.frames, self.alignment = {}, {}
            self.backup_frames, self.backup_alignment = {}, {}
            self.init_edges_and_steps()

        self.work(mark("Falha ao copiar as fotos"), copy, finish)
        if found is None:
            return
        problems = list(found.notes)
        if found.damaged:
            problems.append(tr("Estas fotos não puderam ser lidas e ficaram de fora:\n{names}",
                               names="\n".join(found.damaged)))
        if problems:
            QMessageBox.warning(self, tr("Atenção"), "\n\n".join(problems))
        elif found.expanded:
            name, count = next(iter(found.expanded.items()))
            self.message.emit(tr("{name}: cada uma das {n} páginas virou uma imagem", name=name, n=count))

    def work(self, error_text, task, finish=None):
        """
        Roda task(progress) em segundo plano e, se deu certo, finish() na janela. No fim, a
        tela é atualizada mesmo se houve erro. Devolve True se deu certo.

        task não pode usar a interface; progress é uma função(feitas, total).
        error_text: título do erro, marcado com mark().
        """
        QApplication.setOverrideCursor(Qt.WaitCursor)
        error = None
        keep = self.history.prepare(error_text) if self.history else lambda: None

        def keep_and_run(progress):
            keep()
            return task(progress)

        try:
            background.run(keep_and_run, self.window(), tr("Processando as imagens…"))
            if finish:
                finish()
        except Exception as e:
            error = e
        finally:
            try:
                self.refresh_display()
                if self.history:
                    self.history.finished(error_text)
            finally:
                QApplication.restoreOverrideCursor()
        if error is not None:
            print(f"{error_text}: {error}")
            QMessageBox.critical(self, tr("Erro"), f"{tr(error_text)}:\n{error}")
        return error is None

    def refresh_display(self):
        """Relê as fotos de trabalho do disco."""
        files = self.files()
        self.layer_panel.set_images(files)
        has_images = bool(files)
        for widget in (self.addStepButton, self.addPhotoStepButton, self.downsample_50Button,
                       self.downsample_25Button, self.scaleButton, self.uniformButton, self.heightEdit,
                       self.measureButton, self.typeButton, self.overlayButton, *self.tool_buttons.values()):
            widget.setEnabled(has_images)
        self.alignButton.setEnabled(len(files) > 1)
        self.adjustButton.setEnabled(len(files) > 1)
        self.reloadButton.setEnabled(has_images and bool(self.selected_dir) and Path(self.selected_dir).is_dir())
        self.uncropButton.setEnabled(has_images and self.crop is not None)
        self.restoreButton.setEnabled(has_images and any(self.backup_dir.iterdir()))
        gray = has_images and is_grayscale(files)
        self.grayscaleButton.setEnabled(has_images and not gray)
        if has_images:
            width, height, channels, bits, memory = describe_stack(files)
            self.infoLabel.setText(tr(
                "{n} imagens de {width} × {height} px, {color}, {bits} bits. {memory} MB na memória.",
                n=len(files), width=width, height=height, bits=bits, memory=number(memory, 1),
                color=tr("cinza") if gray else tr("{n} canais", n=channels)))
            if self.crop:
                full_width, full_height = self.full_size()
                self.infoLabel.setText(self.infoLabel.text() + "\n" + tr(
                    "Recorte de fotos de {width} × {height} px.", width=full_width, height=full_height))
        else:
            self.infoLabel.setText(tr("Nenhuma imagem carregada."))
        self.update_details()
        self.images_changed.emit()

    # Tratamento de todas as imagens

    def treated_dir(self):
        """Pasta com as fotos a tratar: as inteiras, se há recorte."""
        return self.uncropped_dir if self.crop else self.stack_dir

    def full_size(self):
        """(largura, altura) das fotos sem o recorte."""
        height, width = photos.info(list_images(self.treated_dir())[0])[0][:2]
        return width, height

    def run_grayscale(self):
        folder, base, crop = self.treated_dir(), self.base_dir(), self.crop

        def convert(progress):
            apply_grayscale(base, progress)
            # O backup também, para Desfazer redução não trazer as cores de volta
            apply_grayscale(self.backup_dir)
            if self.steps:
                apply_recipe(self.recipe(), folder)
            if crop:
                cut_photos(folder, self.stack_dir, crop)

        self.work(mark("Falha ao converter"), convert)

    def run_invert(self):
        self.add_step('invert')

    def run_equalization(self):
        self.add_step('equalize', reference=self.current_name())

    def run_blur(self, size=3):
        self.add_step('blur', size=size)

    def protect_backup(self):
        """Guarda as fotos de antes da primeira redução. Devolve True se guardou."""
        if any(self.backup_dir.iterdir()):
            return False
        copy_photos(self.base_dir(), self.backup_dir)
        return True

    def downsample(self, factor):
        self.set_tool(SELECT)       # Um recorte por aplicar ficaria no tamanho antigo
        saved, folder, base, old, new = [], self.treated_dir(), self.base_dir(), self.crop, None
        if old:
            limits = [max(1, int(side * factor)) for side in self.full_size()]
            x0, y0 = (min(round(v * factor), limit - 1) for v, limit in zip(old[:2], limits))
            x1, y1 = (min(round((v + size) * factor), limit) for v, size, limit in zip(old[:2], old[2:], limits))
            new = (x0, y0, max(1, x1 - x0), max(1, y1 - y0))

        steps = scaled(self.steps, factor)
        edges = {name: [[[x * factor, y * factor] for x, y in polygon] for polygon in polygons]
                 for name, polygons in self.edges.items()}

        def reduce(progress):
            saved.append(self.protect_backup())
            apply_downsampling(base, factor, progress)
            if steps:
                apply_recipe(Recipe(steps, base, new, edges), folder)
            if new:
                cut_photos(folder, self.stack_dir, new)

        def finish():
            if saved[0]:
                self.backup_crop = old
                self.backup_resample = self.resample
                self.backup_frames = dict(self.frames)
                self.backup_alignment = dict(self.alignment)
                self.backup_steps, self.backup_edges = self.steps, self.edges
            self.steps, self.edges = steps, edges
            self.crop = new
            before, after = (box[:2] if box else (0, 0) for box in (old, new))
            self.move_frames(translation(-after[0], -after[1]) @ np.diag([factor, factor, 1.0]) @ translation(*before))
            self.alignment = {name: {**a, 'dx': a['dx'] * factor, 'dy': a['dy'] * factor}
                              for name, a in self.alignment.items()}
            self.set_resample(self.resample * factor)

        self.work(mark("Falha ao reduzir"), reduce, finish)

    def restoreBackup(self):
        self.set_tool(SELECT)

        steps, crop = self.backup_steps, self.backup_crop

        def restore(progress):
            folder = self.uncropped_dir if crop else self.stack_dir
            copy_photos(self.backup_dir, folder, progress)
            if steps:
                copy_photos(self.backup_dir, self.untreated_dir)
                apply_recipe(Recipe(steps, self.untreated_dir, crop, self.backup_edges), folder)
            else:
                clear_folder(self.untreated_dir)
            if crop:
                cut_photos(folder, self.stack_dir, crop)
            else:
                clear_folder(self.uncropped_dir)
            clear_folder(self.backup_dir)

        def finish():
            self.crop, self.backup_crop = crop, None
            self.steps, self.backup_steps = steps, []
            self.edges, self.backup_edges = self.backup_edges, {}
            self.frames, self.alignment = self.backup_frames, self.backup_alignment
            self.backup_frames, self.backup_alignment = {}, {}
            self.set_resample(self.backup_resample)

        self.work(mark("Falha ao desfazer a redução"), restore, finish)

    def set_resample(self, value):
        """Registra o novo tamanho relativo das imagens e avisa quem usa a escala."""
        ratio = self.resample / value
        self.resample = value
        if ratio != 1:
            self.pixel_size_changed.emit(ratio)

    def frame(self, name):
        return self.frames.get(name, np.eye(3))

    def move_frames(self, matrix, only=None):
        """Registra que as fotos (ou só uma) foram transformadas por matrix, em px atuais."""
        for name in [only] if only else [f.name for f in self.files()]:
            self.frames[name] = matrix @ self.frame(name)

    def run_alignment(self):
        """Calcula o alinhamento e aplica se o usuário aprovar a prévia."""
        try:
            alignment = background.run(lambda progress: compute_alignment(self.stack_dir, progress), self.window(),
                                       tr("Comparando as imagens..."), tr("Cancelar"))
        except AlignmentCancelled:
            return
        except Exception as e:
            QMessageBox.warning(self, tr("Alinhar Imagens"), tr("Não foi possível alinhar:\n{error}", error=e))
            return

        dialog = AlignmentDialog(alignment, self, self.correct_zoom)
        if dialog.exec() != QDialog.Accepted:
            return
        self.apply_matrices(dialog.alignment, [dialog.status(i) for i in range(len(alignment.files))],
                            dialog.selected_crop(), dialog.zoomCheck.isChecked())

    def adjust_alignment(self):
        """Ajuste à mão da foto na tela, sem refazer o alinhamento das outras."""
        files, name = self.files(), self.current_name()
        if len(files) < 2:
            return
        sizes = {photos.info(f)[0][1::-1] for f in files}
        if len(sizes) > 1:
            QMessageBox.warning(self, tr("Alinhar Imagens"), tr("As imagens têm tamanhos diferentes: {sizes}", sizes=", ".join(
                f"{w} x {h}" for w, h in sorted(sizes))))
            return
        size, count = sizes.pop(), len(files)
        dialog = ManualAlignmentDialog(files, [STAY] * count, self.names().index(name), self.correct_zoom, size, self,
                                       choose_crop=True)
        if dialog.exec() != QDialog.Accepted:
            return
        changed = {i: m for i, m in dialog.result_matrices().items() if not np.allclose(m, STAY, atol=1e-6)}
        if not changed:
            return
        alignment = Alignment(files, size, 0, [changed.get(i, STAY) for i in range(count)], [0] * count, [0.0] * count)
        self.apply_matrices(alignment, [MANUAL if i == dialog.index else None for i in range(count)],
                            self.common_part(alignment) if dialog.cropCheck.isChecked() else None,
                            dialog.zoomCheck.isChecked())

    def common_part(self, alignment):
        """
        Área comum em px das fotos na tela. Se elas estão recortadas, conta com o que há fora do
        recorte: ele só diminui onde a foto inteira não alcança mais.
        """
        area = common_area(self.whole_alignment(alignment))
        if area is None or not self.crop:
            return area
        cut, area = QRectF(*self.crop), QRectF(*area)
        both = cut.intersected(area)
        if both.isEmpty():
            return None
        both.translate(-cut.topLeft())
        return tuple(int(v) for v in both.getRect())

    def whole_alignment(self, alignment):
        """Calculado na parte recortada e aplicado nas fotos inteiras, que têm outra origem."""
        base, shift = self.base_dir(), translation(*(self.crop[:2] if self.crop else (0, 0)))
        return dataclasses.replace(
            alignment, files=[base / f.name for f in alignment.files], size=self.full_size(),
            matrices=[None if m is None else m if np.array_equal(m, STAY) else
                      (shift @ np.vstack([m, [0, 0, 1]]) @ np.linalg.inv(shift))[:2] for m in alignment.matrices])

    def apply_matrices(self, alignment, statuses, area, zoom):
        """
        Leva as fotos para as posições de alignment. area: o recorte, em px das fotos na tela, ou None.
        statuses: a situação de cada foto; None continua como estava.
        """
        self.set_tool(SELECT)
        folder, base, old = self.treated_dir(), self.base_dir(), self.crop
        x, y = old[:2] if old else (0, 0)
        new = (x + area[0], y + area[1], *area[2:]) if area else old
        whole = self.whole_alignment(alignment)
        edges = self.aligned_edges(whole)

        def align(progress):
            apply_alignment(whole, progress=progress)
            if self.steps:
                apply_recipe(Recipe(self.steps, base, new, edges), folder)
            if new and not old:
                copy_photos(self.stack_dir, self.uncropped_dir)
            if new:
                cut_photos(self.uncropped_dir, self.stack_dir, new)

        def finish():
            self.record_alignment(alignment, statuses)
            self.correct_zoom = zoom
            self.crop, self.edges = new, edges
            if area:
                self.move_frames(translation(-area[0], -area[1]))

        self.work(mark("Falha ao gravar o alinhamento"), align, finish)

    def aligned_edges(self, alignment):
        """A área que cada foto ocupa depois do alinhamento, para o tratamento não pintar o que ficou vazio."""
        width, height = alignment.size
        margin = 1.5        # A interpolação mistura a borda da foto com o vazio
        whole = [[margin, margin], [width - margin, margin], [width - margin, height - margin], [margin, height - margin]]
        half, result = translation(0.5, 0.5), dict(self.edges)
        for file, matrix in zip(alignment.files, alignment.matrices):
            if matrix is None or np.array_equal(matrix, np.eye(2, 3)):
                continue
            move = half @ np.vstack([matrix, [0, 0, 1]]) @ np.linalg.inv(half)
            result[file.name] = [[(move @ (x, y, 1))[:2].tolist() for x, y in polygon]
                                 for polygon in (*self.edges.get(file.name, []), whole)]
        return result

    def init_edges_and_steps(self):
        self.steps, self.backup_steps, self.edges, self.backup_edges = [], [], {}, {}

    def record_alignment(self, alignment, statuses):
        half = translation(0.5, 0.5)    # As matrizes usam o centro do px; a foto na tela, o canto
        for i, (file, matrix, status) in enumerate(zip(alignment.files, alignment.matrices, statuses)):
            info = {'status': status, 'dx': 0.0, 'dy': 0.0, 'angle': 0.0, 'zoom': 1.0, 'blocks': alignment.blocks[i]}
            if alignment.zooms:
                info['measured_zoom'] = alignment.zooms[i]
            elif np.array_equal(matrix, STAY):      # Ajuste à mão de outra foto
                continue
            if matrix is not None:
                info.update(zip(('dx', 'dy', 'angle', 'zoom'), map(float, alignment.movement(i))))
                self.move_frames(half @ np.vstack([matrix, [0, 0, 1]]) @ np.linalg.inv(half), only=file.name)
            before = self.alignment.get(file.name)
            if not alignment.zooms and before:      # O ajuste à mão soma ao que já tinha sido feito
                info = {**before, **{key: before[key] + info[key] for key in ('dx', 'dy', 'angle')},
                        'zoom': before['zoom'] * info['zoom'], 'status': status or before['status']}
            self.alignment[file.name] = {**info, 'status': info['status'] or MANUAL}

    # Ferramentas sobre a foto

    def set_tool(self, tool):
        self.stop_measuring_values()
        self.tool_buttons[tool].setChecked(True)
        self.view.set_tool(tool)
        if self.crop:       # O recorte é ajustado sobre a foto inteira
            self.show_photo()
            if tool == CROP:
                self.view.set_crop(QRectF(*self.crop))
        self.scale_options.setVisible(tool == SCALE)
        self.crop_options.setVisible(tool == CROP)
        if tool == SCALE:
            self.find_bar()
        elif tool == CROP:
            self.update_crop_options()
        elif tool == MEASURE:
            self.show_image_tab()

    def show_layer(self, _):
        """A imagem selecionada na lista mudou."""
        self.store_height()
        crop = self.view.crop
        self.show_photo()
        if crop and self.view.area().contains(crop):
            self.view.set_crop(crop)    # Trocar de foto permite conferir o recorte nas outras
        if self.view.tool == SCALE:
            self.find_bar()
        self.update_image_page()
        self.continue_measuring_values()

    def on_whole_photo(self):
        """A foto inteira está na tela, para ajustar o recorte."""
        return self.crop is not None and self.view.tool == CROP

    def shown_path(self, row):
        path = Path(self.layer_panel.paths()[row])
        return self.uncropped_dir / path.name if self.on_whole_photo() else path

    def show_photo(self):
        self.view.set_photo(self.shown_path(self.layer_panel.row()) if self.names() else None)
        self.update_overlay()
        self.show_measurements()

    def update_overlay(self):
        """Põe a imagem anterior sobre a atual, ou tira."""
        active = self.overlayButton.isChecked()
        self.overlay_options.setVisible(active)
        row, names = self.layer_panel.row(), self.names()
        if not active or not names:
            self.view.set_overlay(None)
            return
        difference, exists = self.overlayMode.currentData(), row > 0
        self.view.set_overlay(self.shown_path(row - 1) if exists else None,
                              1 - self.overlaySlider.value() / 100, difference)
        for widget in (self.overlaySlider, self.actualLabel):
            widget.setVisible(exists and not difference)
        before, now = Path(names[row - 1]).stem, Path(names[row]).stem
        self.previousLabel.setText(
            tr("Esta é a primeira imagem: não há anterior.") if not exists else
            tr("{before} e {now}: o que é igual fica preto", before=before, now=now) if difference else before)
        self.actualLabel.setText(now)

    def show_position(self, point):
        if point is None:
            self.position_changed.emit("")
            return
        sx, sy, unit = self.pixel
        self.position_changed.emit(tr(
            "x {x} {unit}   y {y} {unit}   cinza {gray}", x=significant(point.x() * sx), y=significant(point.y() * sy),
            unit=unit, gray=self.view.gray_at(point)))

    def set_pixel(self, x, y, unit):
        """Tamanho atual do pixel, que vem da escala do volume. unit "px" quer dizer sem escala."""
        changed = (x, y, unit) != self.pixel
        self.pixel = (x, y, unit)
        self.scaleValue.setText(tr("não definido") if unit == "px" else f"{significant(x)} {unit}" if x == y
                                else f"{significant(x)} × {significant(y)} {unit}")
        self.show_measurements()
        if changed and (self.functions or self.photo_values):    # As medidas feitas na foto mudaram de tamanho
            self.on_heights_changed()

    def find_bar(self):
        """Procura a barra de escala na foto mostrada."""
        path = self.current_path()
        if path is None:
            return
        try:
            # Um tratamento, como a inversão, pode ter mudado a etiqueta
            bar = find_scale_bar(inside(read_gray8(self.base_dir() / path.name), self.crop))
        except Exception as e:
            print(f"Erro ao procurar a barra: {e}")
            bar = None
        self.view.set_bar([QPointF(*p) for p in bar] if bar else [])

    def bar_pixel(self):
        """Tamanho do pixel pela barra marcada, ou None se falta algo."""
        if len(self.view.bar) < 2 or not self.barValue.value():
            return None
        delta = self.view.bar[1] - self.view.bar[0]
        length = float(np.hypot(delta.x(), delta.y()))
        return self.barValue.value() / length if length > 1 else None

    def update_scale_options(self):
        bar = self.view.bar
        if len(bar) == 2:
            delta = bar[1] - bar[0]
            self.barLabel.setText(tr("Barra de {length} px =", length=number(np.hypot(delta.x(), delta.y()), 1)))
        else:
            self.barLabel.setText(tr("Clique na outra ponta.") if bar else tr("Clique nas duas pontas da barra."))
        for widget in (self.barValue, self.barUnit, self.barResult):
            widget.setVisible(len(bar) == 2)
        pixel = self.bar_pixel()
        self.barResult.setText(f"{significant(pixel)} {self.barUnit.currentText()}/px" if pixel else
                               tr("Arraste as pontas ou a barra."))
        self.scaleApply.setEnabled(pixel is not None)

    def apply_scale(self):
        self.scale_defined.emit(self.bar_pixel(), self.barUnit.currentText())
        self.set_tool(SELECT)

    def open_scale_dialog(self):
        dialog = ScaleDialog(self.stack_dir, self.resample, self.current_path(), self)
        if dialog.exec() == QDialog.Accepted:
            self.scale_defined.emit(*dialog.result_scale())
            self.set_tool(SELECT)

    def update_crop_options(self):
        box = self.view.crop_box()
        self.cropApply.setEnabled(box is not None)
        self.cropLabel.setText(
            tr("{width} × {height} px, igual em todas as imagens", width=box[2], height=box[3]) if box
            else tr("Arraste sobre a foto para marcar a área que fica"))

    def select_whole(self):
        self.view.set_crop(self.view.area())

    def apply_crop(self):
        box = self.view.crop_box()
        self.set_tool(SELECT)
        self.change_crop(box)

    def undo_crop(self):
        self.set_tool(SELECT)
        self.change_crop(None)

    def change_crop(self, new):
        """new: (x, y, largura, altura) em px da foto inteira, ou None para tirar o recorte."""
        old = self.crop
        if new == (0, 0, *self.full_size()):
            new = None
        if new == old:
            return

        before = self.recipe()

        def cut(progress):
            def treat(folder):      # A equalização só conta o que está dentro do recorte
                if self.steps:
                    apply_recipe(Recipe(self.steps, before.base, new, self.edges), folder, before)

            if new is None:
                copy_photos(self.uncropped_dir, self.stack_dir, progress)
                clear_folder(self.uncropped_dir)
                treat(self.stack_dir)
                return
            if old is None:
                copy_photos(self.stack_dir, self.uncropped_dir)
            treat(self.uncropped_dir)
            cut_photos(self.uncropped_dir, self.stack_dir, new, progress)

        def finish():
            self.crop = new
            before, after = (box[:2] if box else (0, 0) for box in (old, new))
            self.move_frames(translation(before[0] - after[0], before[1] - after[1]))
            count = len(self.files())
            self.message.emit(tr("Recorte aplicado em {n} imagens", n=count) if new else
                              tr("Recorte desfeito em {n} imagens", n=count))

        self.work(mark("Falha ao recortar"), cut, finish)

    # Medidas de cada foto

    def format_line(self, a, b):
        sx, sy, unit = self.pixel
        return f"{significant(np.hypot((b.x() - a.x()) * sx, (b.y() - a.y()) * sy))} {unit}"

    def original_line(self, a, b):
        """[x0, y0, x1, y1] em px da foto original."""
        inverse = np.linalg.inv(self.frame(self.current_name()))
        ends = [(inverse @ (p.x(), p.y(), 1))[:2] for p in (a, b)]
        return [float(v) for end in ends for v in end]

    def add_measurement(self, a, b):
        if self.target:
            self.store_measured_value(self.original_line(a, b))
            return
        self.store_values()     # Um nome escrito e ainda não gravado
        self.measurements.setdefault(self.current_name(), []).append(self.original_line(a, b))
        self.update_values_section()
        self.show_measurements()
        self.nameFields[len(self.measurements[self.current_name()]) - 1].setFocus()     # Pronto para dar um nome

    def remove_measurement(self, index):
        name = self.current_name()
        del self.measurements[name][index]
        if not self.measurements[name]:
            del self.measurements[name]
        self.update_values_section()
        self.show_measurements()

    def current_lines(self):
        return self.lines_on_photo(self.measurements.get(self.current_name(), []))

    def lines_on_photo(self, lines):
        """Linhas em px da foto original, como pares de QPointF na foto mostrada."""
        name = self.current_name()
        frame = self.frame(name)
        if self.on_whole_photo():
            frame = translation(*self.crop[:2]) @ frame
        return [tuple(QPointF(*(frame @ (x, y, 1))[:2]) for x, y in ((x0, y0), (x1, y1)))
                for x0, y0, x1, y1 in lines]

    def show_measurements(self):
        """Põe as medidas da foto na lista e sobre ela."""
        self.update_measure_rows()
        lines = [(a, b, self.format_line(a, b)) for a, b in self.current_lines()]
        # Com mais de uma, o número liga cada linha da foto à da lista
        self.view.set_lines([(a, b, f"{i + 1}: {text}" if len(lines) > 1 else text)
                             for i, (a, b, text) in enumerate(lines)], self.value_lines())

    # Alturas

    def height_values(self):
        return self.heights_for(self.evaluator())

    def thicknesses_for(self, evaluator):
        """Espessura de cada foto no volume, ou None em todas se não há alturas."""
        values = self.heights_for(evaluator)
        if all(v is None for v in values):
            return values
        return [float(t) for t in thicknesses(fill_missing(values), self.combo_strategy.currentData())]

    def layers(self):
        """[(início, espessura), ...] em px internos do volume, sem arredondar."""
        values = fill_missing(self.height_values())
        return [(float(start), float(size)) for start, size in
                calculate(values, self.combo_strategy.currentData(), self.sampling())]

    def sampling(self):
        return sampling(fill_missing(self.height_values()), self.combo_strategy.currentData())

    def height_step(self):
        """(altura por px interno do volume, unidade das alturas). A unidade é "" se ela ou as alturas faltam."""
        known = any(size for size in thicknesses(fill_missing(self.height_values()), self.combo_strategy.currentData(), 0))
        return 1 / self.sampling(), self.unitCombo.currentData() if known else ""

    def with_unit(self, value):
        text = significant(value) if self.height_function else number(value, 6)     # Só o digitado é exato
        return f"{text} {self.unitCombo.currentData()}".rstrip()

    def height_texts(self):
        """Altura de cada foto como aparece na tela."""
        if self.height_function:
            return ["" if value is None else significant(value) for value in self.height_values()]
        return [self.heights.get(name, "") for name in self.names()]

    def store_height(self):
        """Grava o que está no campo. O campo pertence à foto em heightEdit.name."""
        stored = self.store_values()
        if self.height_function:
            return stored
        name = self.heightEdit.property('name')
        text = self.heightEdit.text().strip()
        if not name or text == self.heights.get(name, ""):
            return True
        try:
            parse_height(text)
        except ValueError:
            self.message.emit(tr("“{text}” não é um número. A altura não foi alterada.", text=text))
            self.heightEdit.setText(self.heights.get(name, ""))
            return False
        self.heights[name] = text
        self.on_heights_changed()
        return True

    def next_height(self):
        if self.store_height() and self.layer_panel.row() + 1 < self.imageList.count():
            self.imageList.setCurrentRow(self.layer_panel.row() + 1)
        self.heightEdit.selectAll()

    def fill_uniform(self):
        step = self.uniformSpinbox.value()
        self.set_height_function(None)
        self.heights.update({name: number(i * step, 6) for i, name in enumerate(self.names())})
        self.on_heights_changed()

    def choose_unit(self):
        """O usuário escolheu a unidade das alturas."""
        self.unit_adopted = False
        self.on_heights_changed()

    def on_heights_changed(self):
        self.adopt_unit()
        self.update_details()
        self.heights_changed.emit()

    def import_csv(self):
        path, _ = QFileDialog.getOpenFileName(self, tr("Importar alturas"), "", tr("CSV (*.csv);;Todos (*)"))
        if not path:
            return
        data = load_csv_data(path)
        found = {name: number(data[name], 6) for name in self.names() if name in data}
        if not found and is_ambiguous(path):
            QMessageBox.warning(self, tr("Importar alturas"), tr(
                "Não dá para saber onde cada número termina: neste arquivo, a vírgula separa as colunas "
                "e parece separar também as casas decimais (12,7).\n\n"
                "Salve com ponto e vírgula entre as colunas, ou com ponto nas casas decimais (12.7)."))
            return
        if not found:
            QMessageBox.warning(self, tr("Importar alturas"),
                                tr("Nenhuma linha do arquivo tem o nome de uma destas imagens.\n"
                                "A primeira coluna deve ser o nome da imagem, e a segunda, a altura."))
            return
        self.set_height_function(None)
        self.heights.update(found)
        self.on_heights_changed()
        self.message.emit(tr("{n} de {total} alturas importadas", n=len(found), total=len(self.names())))

    def export_csv(self):
        path, _ = QFileDialog.getSaveFileName(self, tr("Exportar alturas"), tr("alturas.csv"), "CSV (*.csv)")
        if not path:
            return
        self.store_height()
        if save_csv_data(path, *self.csv_table()):
            self.message.emit(tr("{n} alturas exportadas", n=sum(v is not None for v in self.height_values())))
        else:
            QMessageBox.critical(self, tr("Erro"), tr("Falha ao gravar o arquivo. Verifique permissões."))

    def open_gif_dialog(self):
        GifExportDialog(self.stack_dir, self.temp_dir, self).exec()

    # O que aparece no painel e na lista

    def update_details(self):
        names, values = self.names(), self.height_values()
        strategy = self.combo_strategy.currentData()
        filled = [v for v in values if v is not None]
        warnings = self.add_formula_warnings(height_warnings(values), values)
        for i, name in enumerate(names):
            status = self.alignment.get(name, {}).get('status')
            if status in NEEDS_REVIEW:
                text = tr("Alinhamento: não encaixou") if status == 'Não encaixou' else tr("Alinhamento: confira o encaixe")
                warnings[i] = f"{warnings[i]}\n{text}" if warnings[i] else text
            if self.is_different(name):
                text = tr("Tratamento diferente do das outras")
                warnings[i] = f"{warnings[i]}\n{text}" if warnings[i] else text
        sizes = [float(s) for s in thicknesses(fill_missing(values), strategy)] if filled else [1.0] * len(names)
        self.layer_panel.set_details(self.height_texts(), warnings, sizes)

        picture = self.assets_dir / f"strategy_{strategy}.png"
        self.combo_strategy.setToolTip(
            tr("Como a altura digitada se relaciona com a fatia.") +
            (f'<br><img src="{picture.as_posix()}" width="{theme.px(280)}">' if picture.exists() else ""))
        self.update_formula_choice()
        if not names:
            self.heightsLabel.setText("")
        elif not filled and self.height_function:
            needed = ", ".join(m.name for m in self.height_measures())
            self.heightsLabel.setText(tr("Digite ou meça {names} em cada foto, na aba Imagem.", names=needed) if needed
                                      else tr("A função não deu resultado em nenhuma foto."))
        elif not filled:
            self.heightsLabel.setText(tr("Digite a altura de cada foto na aba Imagem, preencha com um passo igual "
                                      "ou importe um CSV pelo menu Arquivo."))
        else:
            self.heightsLabel.setText(tr(
                "{n} de {total} alturas. Camadas de {low} a {high}, {height} no total.", n=len(filled), total=len(names),
                low=self.with_unit(min(sizes)), high=self.with_unit(max(sizes)), height=self.with_unit(sum(sizes))))
        self.update_alignment_summary()
        self.update_image_page()

    def alignment_summary(self):
        """(texto curto, nomes das fotos a conferir)"""
        known = [n for n in self.names() if n in self.alignment]
        if not known:
            return tr("Não alinhadas"), []
        review = [n for n in known if self.alignment[n]['status'] in NEEDS_REVIEW]
        return tr("Alinhadas, {n} a conferir", n=len(review)) if review else tr("Alinhadas"), review

    def update_alignment_summary(self):
        text, review = self.alignment_summary()
        links = ", ".join(f'<a href="{n}" style="color:{theme.current.accent_text}">{Path(n).stem}</a>' for n in review)
        self.alignLabel.setText(f"{text}: {links}" if review else text if self.alignment else
                                tr("As imagens ainda não foram alinhadas."))

    def update_image_page(self):
        name = self.current_name()
        self.heightEdit.setProperty('name', name)
        self.update_values_section()
        self.update_step_rows()
        if name is None:
            self.imageTab.setText(tr("Imagem"))
            self.heightEdit.clear()
            for label in (self.removedValue, self.thicknessValue):
                label.setText("")
            self.heightNote.hide()
            self.alignValues.hide()
            self.alignNote.setText("")
            self.show_measurements()
            return
        row, stem = self.layer_panel.row(), Path(name).stem
        short = stem if len(stem) <= 12 else f"{stem[:5]}…{stem[-5:]}"
        self.imageTab.setText(tr("Imagem {name}", name=short))

        values = self.height_values()
        text = self.height_texts()[row]
        if self.heightEdit.text() != text:
            self.heightEdit.setText(text)
        if row == 0 or values[row] is None or values[row - 1] is None:
            self.removedValue.setText("–")
        else:
            self.removedValue.setText(self.with_unit(abs(values[row] - values[row - 1])))
        filled = any(v is not None for v in values)
        self.thicknessValue.setText(self.with_unit(
            thicknesses(fill_missing(values), self.combo_strategy.currentData())[row]) if filled else "–")
        warning = self.add_formula_warnings(height_warnings(values), values)[row]
        self.heightNote.setText(warning or "")
        self.heightNote.setVisible(bool(warning))

        info = self.alignment.get(name)
        self.alignValues.setVisible(info is not None)
        self.alignNote.setVisible(info is None)
        self.alignNote.setText(tr("Esta imagem ainda não foi alinhada."))
        if info:
            moved = info['status'] != "Não encaixou"
            texts = [tr(info['status']), tr("{x} e {y} px", x=number(info['dx'], 1), y=number(info['dy'], 1)),
                     f"{number(info['angle'], 2)}°", f"{number(info['zoom'] * 100, 2)}%", str(info['blocks'])]
            measured = info.get('measured_zoom')
            if measured and abs(measured - 1) > ZOOM_LIMIT and abs(info['zoom'] - 1) < 1e-6:
                texts[3] = tr("{zoom}%, não corrigida", zoom=number(measured * 100, 2))
            for i, (label, text) in enumerate(zip(self.alignFields, texts)):
                label.setText(text if moved or i == 0 else "–")
        self.show_measurements()

    def update_theme(self):
        self.update_alignment_summary()
        self.update_step_rows()
        self.view.viewport().update()
        self.imageList.viewport().update()
        self.layer_panel.profile.update()

    # Projeto

    def get_state(self):
        def lists(frames):
            return {name: frame.tolist() for name, frame in frames.items()}
        return {
            'source_dir': self.selected_dir,
            'order': list(self.order),
            'natural_order': True,
            'resample': self.resample,
            'backup_resample': self.backup_resample,
            'crop': self.crop and list(self.crop),
            'backup_crop': self.backup_crop and list(self.backup_crop),
            'blur': 3,      # Não é lido: versões anteriores do programa precisam dele para abrir o projeto
            'steps': self.steps,
            'backup_steps': self.backup_steps,
            'edges': self.edges,
            'backup_edges': self.backup_edges,
            'measurements': {name: [list(line) for line in lines] for name, lines in self.measurements.items()},
            'frames': lists(self.frames),
            'backup_frames': lists(self.backup_frames),
            'alignment': self.alignment,
            'backup_alignment': self.backup_alignment,
            'correct_zoom': self.correct_zoom,
        }

    def get_depth_state(self):
        return {
            'values': {name: self.heights.get(name, "") for name in self.names()},
            'uniform': False,
            'uniform_step': self.uniformSpinbox.value(),
            'direction': 'inc',     # Não muda o cálculo; mantido para versões anteriores do programa
            'strategy': self.combo_strategy.currentData(),
            'height_unit': self.unitCombo.currentData(),
            'functions': self.get_function_state(),
            'layers': [list(layer) for layer in self.layers()],
        }

    def get_editable_state(self):
        """O que Desfazer traz de volta, sem os valores calculados nem os campos dos botões."""
        return {'import': self.get_state(), 'depth': {
            'values': dict(self.heights), 'strategy': self.combo_strategy.currentData(),
            'height_unit': self.unitCombo.currentData(), 'functions': self.get_function_state()}}

    def set_editable_state(self, state, photo=None):
        """As fotos já devem estar no lugar. photo: a que deve aparecer."""
        name, tool, depth = photo or self.current_name(), self.view.tool, state['depth']
        self.set_state(state['import'], {**depth, 'uniform_step': self.uniformSpinbox.value()})
        self.heights = dict(depth['values'])    # Também as das fotos apagadas
        if name in self.names():
            self.imageList.setCurrentRow(self.names().index(name))
        if tool == MEASURE and self.names():    # Desfazer uma medida não interrompe a medição
            self.set_tool(MEASURE)
        self.heights_changed.emit()

    def set_state(self, state, depth):
        """As fotos do projeto já devem estar em stack_dir."""
        self.heightEdit.setProperty('name', None)   # O campo ainda tem o texto do trabalho anterior
        self.selected_dir = state['source_dir']
        order = state.get('order', [])
        if not order and not state.get('natural_order'):
            # Projetos de antes da ordem pelo número (1, 2, 10) abrem na que tinham (1, 10, 2)
            order = [f.name for f in sorted(self.stack_dir.iterdir())]
        self.set_order(order)
        self.resample = state['resample']
        self.backup_resample = state['backup_resample']
        self.crop = None
        self.set_tool(SELECT)       # As fotos da lista ainda são as do trabalho anterior
        # Nos projetos de antes do recorte ajustável, o que foi cortado não está no arquivo
        self.crop, self.backup_crop = (tuple(box) if box else None
                                       for box in (state.get('crop'), state.get('backup_crop')))
        # Nos projetos de antes das etapas, os tratamentos já feitos são parte das fotos
        self.steps, self.backup_steps = state.get('steps', []), state.get('backup_steps', [])
        self.edges, self.backup_edges = state.get('edges', {}), state.get('backup_edges', {})
        # Projetos salvos antes da área Imagens não têm os itens abaixo
        self.measurements = {n: [list(line) for line in lines] for n, lines in state.get('measurements', {}).items()}
        self.frames = {n: np.array(m) for n, m in state.get('frames', {}).items()}
        self.backup_frames = {n: np.array(m) for n, m in state.get('backup_frames', {}).items()}
        self.alignment = state.get('alignment', {})
        self.backup_alignment = state.get('backup_alignment', {})
        self.correct_zoom = state.get('correct_zoom', True)

        for widget in (self.uniformSpinbox, self.combo_strategy, self.unitCombo):
            widget.blockSignals(True)
        self.uniformSpinbox.setValue(depth['uniform_step'])
        self.combo_strategy.setCurrentIndex(self.combo_strategy.findData(depth['strategy']))
        self.unitCombo.setCurrentIndex(max(0, self.unitCombo.findData(depth['height_unit'])))
        for widget in (self.uniformSpinbox, self.combo_strategy, self.unitCombo):
            widget.blockSignals(False)
        # Eles também omitiam as alturas "0.0", que era o valor inicial da tabela
        missing = "0" if depth['values'] and 'measurements' not in state else ""
        self.heights = {file.name: depth['values'].get(file.name, missing) for file in self.files()}
        self.set_function_state(depth)
        self.imageList.setCurrentRow(0)
        self.refresh_display()
