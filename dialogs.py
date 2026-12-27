"""Janelas de apoio: GIF e barra de escala em outra foto."""
import shutil
from pathlib import Path

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QImage, QMovie, QPixmap
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFileDialog,
                               QFrame, QGraphicsPixmapItem, QGraphicsScene, QGraphicsView, QHBoxLayout,
                               QHeaderView, QLabel, QMessageBox, QPushButton, QSizePolicy, QSlider, QSpinBox,
                               QTableWidget, QTableWidgetItem, QVBoxLayout)

from alignment import common_area, list_images, overlay, read_gray8
from i18n import mark, tr
from photo_view import SCALE, PhotoView
from qt_images import photo_pixmap
from scale_bar import find_scale_bar

UNITS = ["px", "mm", "μm", "cm", "nm"]

class GifExportDialog(QDialog):
    def __init__(self, stack_dir, temp_dir, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Exportar GIF Animado"))
        self.resize(500, 600)
        
        self.stack_dir = stack_dir
        self.temp_dir = temp_dir
        self.preview_path = self.temp_dir / "preview.gif"
        
        # Layout Principal
        layout = QVBoxLayout(self)
        
        # 1. Área de Visualização (Onde o GIF vai tocar)
        self.lbl_preview = QLabel(tr("Gerando Preview..."))
        self.lbl_preview.setAlignment(Qt.AlignCenter)
        self.lbl_preview.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.lbl_preview.setStyleSheet("background-color: #222; color: white;")
        layout.addWidget(self.lbl_preview)
        
        # 2. Controles
        controls_layout = QHBoxLayout()
        
        controls_layout.addWidget(QLabel(tr("Velocidade (FPS):")))
        self.spin_fps = QSpinBox()
        self.spin_fps.setRange(1, 60)
        self.spin_fps.setValue(10) # Padrão 10 FPS
        self.spin_fps.setSuffix(" fps")
        self.spin_fps.valueChanged.connect(self.generate_preview) # Regenera se mudar velocidade
        controls_layout.addWidget(self.spin_fps)
        
        controls_layout.addStretch()
        
        self.btn_save = QPushButton(tr("Salvar GIF no Computador"))
        self.btn_save.clicked.connect(self.save_file)
        self.btn_save.setStyleSheet("background-color: #4CAF50; color: white; font-weight: bold; padding: 10px;")
        controls_layout.addWidget(self.btn_save)
        
        layout.addLayout(controls_layout)
        
        # Gera o primeiro preview ao abrir
        self.generate_preview()

    def generate_preview(self):
        fps = self.spin_fps.value()
        duration_ms = int(1000 / fps) # Converte FPS para milissegundos (ex: 10fps = 100ms)
        
        self.lbl_preview.setText(tr("Gerando..."))
        QApplication.setOverrideCursor(Qt.WaitCursor)
        
        try:
            from image_processing import generate_gif
            success = generate_gif(self.stack_dir, self.preview_path, duration_ms)
            
            if success:
                self.show_animation()
            else:
                self.lbl_preview.setText(tr("Erro ao gerar GIF."))
                
        except Exception as e:
            self.lbl_preview.setText(tr("Erro: {error}", error=e))
            print(e)
            
        QApplication.restoreOverrideCursor()

    def show_animation(self):
        # Usa QMovie para tocar o GIF na interface
        self.movie = QMovie(str(self.preview_path))

        self.movie.jumpToFrame(0) # Começa do primeiro frame
        self.gif_original_size = self.movie.currentImage().size()

        self.lbl_preview.setMovie(self.movie)
        self.movie.start()

    def save_file(self):
        # Abre diálogo para salvar
        options = QFileDialog.Options()
        file_path, _ = QFileDialog.getSaveFileName(self, tr("Salvar GIF"), "stack.gif", tr("Imagem GIF (*.gif)"), options=options) # Retorna o file_path e o filtro selecionado
        
        if file_path:
            try:
                shutil.copy2(self.preview_path, file_path)

                QMessageBox.information(self, tr("Sucesso"), tr("GIF salvo em:\n{path}", path=file_path))
                self.accept() # Fecha a janela
            except Exception as e:
                print(f"Erro ao salvar: {e}")

    def resizeEvent(self, event):
        """Chamado automaticamente sempre que o diálogo é redimensionado."""
        # Chama a implementação padrão primeiro
        super().resizeEvent(event)
        
        # Verifica se temos o filme e se já capturamos o tamanho original
        if hasattr(self, 'movie') and self.movie and hasattr(self, 'gif_original_size'):
            
            # 1. Qual o tamanho disponível no label agora?
            available_size = self.lbl_preview.size()
            
            # 2. Calcula o novo tamanho mantendo a proporção.
            # O método .scaled() do QSize faz a matemática difícil para nós.
            # Qt.KeepAspectRatio é a chave aqui.
            new_size = self.gif_original_size.scaled(available_size, Qt.KeepAspectRatio)
            
            # 3. Aplica o novo tamanho calculado ao filme
            self.movie.setScaledSize(new_size)

class ScaleDialog(QDialog):
    """ Define o tamanho do pixel a partir das duas pontas da barra de escala. """
    def __init__(self, stack_dir, resample=1.0, image_path=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Definir Escala pela Barra"))
        self.resize(900, 700)
        self.resample = resample
        self.external = False   # True quando a foto não é do stack

        layout = QVBoxLayout(self)

        top = QHBoxLayout()
        top.addWidget(QLabel(tr("Imagem:")))
        self.imageCombo = QComboBox()
        for file in list_images(stack_dir):
            self.imageCombo.addItem(file.name, str(file))
        top.addWidget(self.imageCombo, stretch=1)
        self.otherButton = QPushButton(tr("Abrir outra foto..."))
        self.otherButton.setToolTip(tr("Use quando a barra foi cortada das imagens do stack.\nA foto precisa ter a mesma ampliação e o tamanho original da câmera."))
        self.otherButton.clicked.connect(self.open_other)
        top.addWidget(self.otherButton)
        layout.addLayout(top)

        self.view = PhotoView()
        self.view.set_tool(SCALE)
        self.view.bar_changed.connect(lambda: self.update_result())
        layout.addWidget(self.view)

        self.hintLabel = QLabel()
        self.hintLabel.setWordWrap(True)
        layout.addWidget(self.hintLabel)

        bottom = QHBoxLayout()
        bottom.addWidget(QLabel(tr("Valor escrito na barra:")))
        self.valueSpin = QDoubleSpinBox()
        self.valueSpin.setRange(0, 1000000)
        self.valueSpin.setDecimals(3)
        self.valueSpin.valueChanged.connect(self.update_result)
        bottom.addWidget(self.valueSpin)
        self.unitCombo = QComboBox()
        self.unitCombo.addItems(UNITS[1:])
        self.unitCombo.setCurrentText("μm")
        self.unitCombo.currentTextChanged.connect(self.update_result)
        bottom.addWidget(self.unitCombo)
        self.resultLabel = QLabel()
        bottom.addWidget(self.resultLabel, stretch=1)
        btn_cancel = QPushButton(tr("Cancelar"), clicked=self.reject)
        self.applyButton = QPushButton(tr("Aplicar"), clicked=self.accept)
        self.applyButton.setDefault(True)
        bottom.addWidget(btn_cancel)
        bottom.addWidget(self.applyButton)
        layout.addLayout(bottom)

        if image_path:
            self.imageCombo.setCurrentIndex(max(0, self.imageCombo.findData(str(image_path))))
        self.imageCombo.currentIndexChanged.connect(
            lambda: self.load_image(self.imageCombo.currentData(), False))
        self.load_image(self.imageCombo.currentData(), False)

    def open_other(self):
        path, _ = QFileDialog.getOpenFileName(
            self, tr("Foto com a barra de escala"), "", tr("Imagens (*.png *.jpg *.jpeg *.bmp *.tif *.tiff)"))
        if path:
            self.load_image(path, True)

    def load_image(self, path, external):
        if photo_pixmap(path).isNull():
            QMessageBox.warning(self, tr("Atenção"), tr("Não foi possível abrir a imagem:\n{path}", path=path))
            return
        self.external = external
        self.setWindowTitle(tr("Definir Escala pela Barra: {name}", name=Path(path).name))
        self.view.set_photo(path)
        try:
            bar = find_scale_bar(read_gray8(path))
        except Exception as e:
            print(f"Erro ao procurar a barra: {e}")
            bar = None
        self.set_points([QPointF(*p) for p in bar] if bar else [])
        if bar:
            self.hintLabel.setText(tr("<i>A barra foi localizada. Arraste as pontas ou a barra inteira para ajustar, ou clique nas duas pontas para marcar de novo.</i>"))
        else:
            self.hintLabel.setText(tr("<i>Clique nas duas pontas da barra. Use a roda do mouse para o zoom e arraste para mover a foto.</i>"))
        self.view.focus_bar()

    def showEvent(self, event):
        super().showEvent(event)
        self.view.focus_bar()

    def set_points(self, points):
        self.view.set_bar(points)

    def bar_length(self):
        if len(self.view.bar) < 2:
            return 0
        delta = self.view.bar[1] - self.view.bar[0]
        return float(np.hypot(delta.x(), delta.y()))

    def result_scale(self):
        """ (tamanho do pixel das imagens atuais, unidade) """
        pixel = self.valueSpin.value() / self.bar_length()
        if self.external:
            pixel /= self.resample # A outra foto não passou pelo downsampling
        return pixel, self.unitCombo.currentText()

    def update_result(self):
        length = self.bar_length()
        ready = length > 1 and self.valueSpin.value() > 0
        self.applyButton.setEnabled(ready)
        if ready:
            pixel, unit = self.result_scale()
            self.resultLabel.setText(tr("Barra de {length} px: <b>{pixel} {unit}/px</b>", length=f"{length:.1f}",
                                        pixel=f"{pixel:.5g}", unit=unit))
        elif length > 1:
            self.resultLabel.setText(tr("Barra de {length} px: digite o valor", length=f"{length:.1f}"))
        else:
            self.resultLabel.setText(tr("Marque as duas pontas"))
