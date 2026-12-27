"""Janela que exporta o volume, a malha do material e a imagem da vista 3D."""
from pathlib import Path

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                               QFileDialog, QFormLayout, QLabel, QMessageBox, QSpinBox, QStackedWidget, QVBoxLayout,
                               QWidget)

import i18n
import theme
from exporting import ExportError, slice_pages, solid_mesh, uniform_slices, write_mesh, write_table, write_tiff
from i18n import tr
from images_area import significant

VOLUME, MESH, IMAGE = range(3)
MAX_PAGES = 1000


class ExportDialog(QDialog):
    def __init__(self, volume, images, parent=None):
        """volume: o VolumeWidget, já com as fotos atuais; images: a ImagesArea."""
        super().__init__(parent)
        self.setWindowTitle(tr("Exportar volume, malha ou imagem"))
        self.volume, self.names, self.folder = volume, images.names(), images.selected_dir
        geometry = volume.real_geometry()
        manager = volume.manager
        # Sem escala, tudo sai em px; o arquivo ainda abre, mas sem medidas reais
        self.dx, self.dy, self.thickness, self.unit = geometry or (
            1.0, 1.0, manager.z_thicknesses * volume.scale_manager.z_step, "px")
        self.thickness = np.asarray(self.thickness, float)

        layout = QVBoxLayout(self)
        self.kind = QComboBox()
        self.kind.addItems([tr("Volume em fatias (TIFF)"), tr("Malha do material (STL ou PLY)"),
                            tr("Imagem da vista 3D (PNG)")])
        layout.addWidget(self.kind)
        self.pages = QStackedWidget()
        for build in (self._volume_page, self._mesh_page, self._image_page):
            self.pages.addWidget(build())
        layout.addWidget(self.pages)
        self.note = QLabel()
        self.note.setObjectName('muted')
        self.note.setWordWrap(True)
        self.note.setMinimumWidth(theme.px(420))
        layout.addWidget(self.note)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Close)
        buttons.accepted.connect(self.export)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self.kind.currentIndexChanged.connect(self.pages.setCurrentIndex)
        self.kind.currentIndexChanged.connect(self.update_note)
        self.layout_combo.currentIndexChanged.connect(self.update_note)
        self.step.valueChanged.connect(self.update_note)
        self.scale.valueChanged.connect(self.update_note)
        self.update_note()

    def _form(self):
        page = QWidget()
        form = QFormLayout(page)
        form.setContentsMargins(0, theme.px(8), 0, theme.px(8))
        return page, form

    def _volume_page(self):
        page, form = self._form()
        self.layout_combo = QComboBox()
        self.layout_combo.addItems([tr("Fatias com passo igual"), tr("Uma página por foto")])
        form.addRow(tr("Conteúdo"), self.layout_combo)
        self.step = QDoubleSpinBox()
        self.step.setDecimals(4)
        self.step.setSuffix(f" {self.unit}")
        total, thinnest = self.thickness.sum(), self.thickness[self.thickness > 0].min()
        self.step.setRange(max(0.0001, total / MAX_PAGES), max(0.0001, total))
        self.step.setValue(min(thinnest, self.dx))
        self.step.setToolTip(tr("Distância entre as fatias. Com a espessura da camada mais fina, nenhuma foto se perde."))
        form.addRow(tr("Passo em Z"), self.step)
        self.smooth = QCheckBox(tr("Suavizar entre as camadas"))
        self.smooth.setToolTip(tr("Cria tons intermediários entre uma foto e a seguinte.\n"
                                  "Para medir em outro programa, deixe desligado."))
        form.addRow("", self.smooth)
        return page

    def _mesh_page(self):
        page, form = self._form()
        self.resolution = QSpinBox()
        self.resolution.setRange(1, 16)
        self.resolution.setValue(self.volume.resolution_spin.value())
        self.resolution.setSuffix(" px")
        form.addRow(tr("Tamanho do voxel"), self.resolution)
        self.faces = QSpinBox()
        self.faces.setRange(10_000, 20_000_000)
        self.faces.setSingleStep(100_000)
        self.faces.setValue(1_000_000)
        self.faces.setToolTip(tr("Acima disto, o voxel cresce até caber."))
        form.addRow(tr("Limite de faces"), self.faces)
        return page

    def _image_page(self):
        page, form = self._form()
        self.scale = QSpinBox()
        self.scale.setRange(1, 8)
        self.scale.setValue(3)
        self.scale.setPrefix("× ")
        form.addRow(tr("Tamanho em relação à tela"), self.scale)
        self.transparent = QCheckBox(tr("Fundo transparente"))
        self.transparent.setChecked(True)
        form.addRow("", self.transparent)
        return page

    def update_note(self):
        manager = self.volume.manager
        kind = self.kind.currentIndex()
        if kind == VOLUME:
            uniform = self.layout_combo.currentIndex() == 0
            self.step.setEnabled(uniform)
            self.smooth.setEnabled(uniform)
            count = len(uniform_slices(self.thickness, self.step.value())[0]) if uniform else len(self.thickness)
            size = significant(count * manager.volume[0].nbytes / 1e6)
            text = (tr("{n} páginas, {size} MB. O tamanho do voxel vai no arquivo, e o ImageJ e o Fiji o leem.",
                       n=count, size=size) if uniform else
                    tr("{n} páginas, {size} MB. O TIFF só guarda um passo em Z, o médio; as espessuras de verdade "
                       "vão em um CSV ao lado.", n=count, size=size))
        elif kind == MESH:
            threshold = self.volume.threshold_spin.value()
            if not manager.is_grayscale:
                text = tr("As fotos estão coloridas. Use Escala de cinza, na área Imagens.")
            elif self.volume.voxel_inverted:
                text = tr("Superfície do que está abaixo do limiar {threshold} (a parte escura), dentro dos cortes atuais. "
                          "O STL não guarda a unidade: os números estão em {unit}.", threshold=threshold, unit=self.unit)
            else:
                text = tr("Superfície do que está acima do limiar {threshold}, dentro dos cortes atuais. O STL não guarda "
                          "a unidade: os números estão em {unit}.", threshold=threshold, unit=self.unit)
            own = len(self.volume.own_layers())
            if own and manager.is_grayscale:
                text += " " + (tr("1 foto usa um limiar próprio.") if own == 1 else
                               tr("{n} fotos usam um limiar próprio.", n=own))
        else:
            window = self.volume.plotter.window_size
            text = tr("{w} × {h} px, com a posição atual da câmera.",
                      w=window[0] * self.scale.value(), h=window[1] * self.scale.value())
        if kind != IMAGE and self.unit == "px":
            text += " " + tr("Falta a escala da foto ou a unidade das alturas, então as medidas saem em px.")
        self.note.setText(text)

    def export(self):
        kind = self.kind.currentIndex()
        if kind == MESH and not self.volume.manager.is_grayscale:
            return
        suffix, filters = (("volume.tif", "TIFF (*.tif)"), ("malha.stl", "STL (*.stl);;PLY (*.ply)"),
                           ("vista.png", "PNG (*.png)"))[kind]
        name = f"{Path(self.folder).name if self.folder else 'rec3d'}_{suffix}"
        path, _ = QFileDialog.getSaveFileName(self, self.windowTitle(), name, filters)
        if not path:
            return
        path = Path(path)
        allowed = ('.stl', '.ply') if kind == MESH else ('.tif', '.tiff') if kind == VOLUME else ('.png',)
        if path.suffix.lower() not in allowed:
            path = path.with_name(path.name + allowed[0])
        if self.write(kind, path):
            self.accept()

    def write(self, kind, path):
        """Grava e devolve True se deu certo."""
        QApplication.setOverrideCursor(Qt.WaitCursor)
        message = error = None
        try:
            message = (self.write_volume, self.write_solid, self.write_image)[kind](path)
        except ExportError as problem:
            error = str(problem)
        except PermissionError:
            error = tr("O arquivo não pôde ser gravado. Ele está aberto em outro programa?")
        except (OSError, MemoryError) as problem:
            error = tr("O arquivo não pôde ser gravado: {error}", error=problem)
        finally:
            QApplication.restoreOverrideCursor()
        if error:
            QMessageBox.critical(self, tr("Exportar"), error)
        elif message:
            QMessageBox.information(self, tr("Exportar"), message)
        return error is None

    def write_volume(self, path):
        volume, pixel = self.volume.manager.volume, (self.dx, self.dy)
        if self.layout_combo.currentIndex() == 0:
            centres, step, _ = uniform_slices(self.thickness, self.step.value())
            pages = slice_pages(volume, self.thickness, step, self.smooth.isChecked())
            write_tiff(path, pages, len(centres), volume.shape[1:], volume.dtype, pixel, step, self.unit)
            return None
        write_tiff(path, iter(volume), len(volume), volume.shape[1:], volume.dtype, pixel,
                   self.thickness.mean(), self.unit)
        table = path.with_name(f"{path.stem}_{tr('espessuras')}.csv")
        start = np.cumsum(self.thickness) - self.thickness
        write_table(table, [tr("Página"), tr("Imagem"), tr("Início em Z ({unit})", unit=self.unit),
                            tr("Espessura ({unit})", unit=self.unit)],
                    [[i + 1, name, start[i], self.thickness[i]] for i, name in enumerate(self.names)], i18n.decimal())
        return tr("As espessuras estão em {name}.", name=table.name)

    def write_solid(self, path):
        volume = self.volume
        low, high = volume.cut_ranges['z']
        total = self.thickness.sum()
        _, rows, columns = volume.get_cut_box()
        box = ((low / 100 * total, max(high, low + 0.01) / 100 * total), rows, columns)
        photos, threshold = volume.visible_solid()
        made = solid_mesh(photos, self.thickness, (self.dx, self.dy), box, threshold, self.resolution.value(), self.faces.value())
        if made is None:
            raise ExportError(tr("Nada passa deste limiar."))
        write_mesh(path, made[0])
        if made[1] > self.resolution.value():
            return tr("O voxel ficou com {n} px para a malha caber no limite de faces.", n=made[1])
        return None

    def write_image(self, path):
        self.volume.plotter.screenshot(str(path), transparent_background=self.transparent.isChecked(),
                                       scale=self.scale.value(), return_img=False)
