"""Ajustes de um tratamento, com a prévia na foto mostrada e o efeito na área escura dela."""
import threading
from pathlib import Path

import numpy as np
from PySide6.QtCore import QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QGridLayout, QHBoxLayout, QLabel,
                               QPushButton, QSpinBox, QVBoxLayout)

import theme
from formatting import number
from i18n import tr
from image_processing import inside
from photo_view import PhotoView
from photos import to_uint8
from qt_images import to_qimage
from treatments import KINDS, PHOTO

DELAY = 250     # Milissegundos sem mudar nada até refazer a prévia


class TreatmentDialog(QDialog):
    ready = Signal(int, object)     # (número do pedido, (antes, depois) ou o erro)

    def __init__(self, area, step, index, replace=False, choose_photo=False, parent=None):
        """
        area: a ImagesArea. step: a etapa mostrada primeiro, na posição index da lista.
        replace: ela troca a que está ali. choose_photo: pergunta se vale para todas ou só para esta foto.
        """
        super().__init__(parent)
        self.area, self.start, self.index, self.replace = area, step, index, replace
        self.kind, self.name = KINDS[step['kind']], area.current_name()
        stem = Path(self.name).stem
        self.setWindowTitle(tr("{treatment}, só na imagem {name}", treatment=tr(self.kind.name), name=stem)
                            if step['photo'] and not choose_photo else tr(self.kind.name))
        self.resize(theme.px(900), theme.px(700))
        layout = QVBoxLayout(self)

        tip = QLabel(tr(self.kind.tip))
        tip.setWordWrap(True)
        layout.addWidget(tip)
        self.view = PhotoView()
        layout.addWidget(self.view, stretch=1)

        below = QHBoxLayout()
        self.beforeCheck = QCheckBox(tr("Mostrar antes"))
        self.beforeCheck.setToolTip(tr("A foto sem esta etapa, com as outras."))
        self.beforeCheck.toggled.connect(self.show_preview)
        below.addWidget(self.beforeCheck)
        self.effectLabel = QLabel()
        self.effectLabel.setWordWrap(True)
        below.addWidget(self.effectLabel, stretch=1)
        layout.addLayout(below)

        form = QGridLayout()
        form.setHorizontalSpacing(theme.px(10))
        self.fields = {}
        for row, param in enumerate(self.kind.params):
            field = self._field(param, step['params'].get(param.key, param.default))
            field.setToolTip(tr(param.tip) if param.tip else "")
            self.fields[param.key] = field
            form.addWidget(QLabel(tr(param.label)), row, 0)
            form.addWidget(field, row, 1)
        self.photoCombo = QComboBox()
        self.photoCombo.addItem(tr("Todas as fotos"), None)
        self.photoCombo.addItem(tr("Só a imagem {name}", name=stem), self.name)
        self.photoCombo.setCurrentIndex(1 if step['photo'] else 0)
        self.photoCombo.currentIndexChanged.connect(self.update_note)
        if choose_photo:
            form.addWidget(QLabel(tr("Aplicar em")), len(self.fields), 0)
            form.addWidget(self.photoCombo, len(self.fields), 1)
        form.setColumnStretch(2, 1)
        layout.addLayout(form)
        self.noteLabel = QLabel()
        self.noteLabel.setObjectName('warning')
        self.noteLabel.setWordWrap(True)
        layout.addWidget(self.noteLabel)

        buttons = QHBoxLayout()
        buttons.addStretch()
        buttons.addWidget(QPushButton(tr("Cancelar"), clicked=self.reject, autoDefault=False))
        self.applyButton = QPushButton(tr("Aplicar"), clicked=self.accept)
        self.applyButton.setObjectName('primary')
        self.applyButton.setDefault(True)
        buttons.addWidget(self.applyButton)
        layout.addLayout(buttons)

        # Uma conta de cada vez; se algo mudou durante ela, só o último pedido é feito em seguida
        self.images = None
        self.wanted = self.running = 0
        self.ready.connect(self.receive)
        self.timer = QTimer(self, interval=DELAY, singleShot=True)
        self.timer.timeout.connect(self.compute)
        self.update_note()
        self.change()

    def _field(self, param, value):
        if param.options == PHOTO:
            field = QComboBox()
            for name in self.area.names():
                field.addItem(Path(name).stem, name)
            if field.findData(value) < 0:       # A referência já saiu do projeto, e o ajuste dela ficou
                field.addItem(Path(value).stem, value)
            field.setCurrentIndex(field.findData(value))
        elif param.options:
            field = QComboBox()
            for key, text in param.options:
                field.addItem(tr(text), key)
            field.setCurrentIndex(field.findData(value))
        else:
            field = QSpinBox() if isinstance(param.default, int) else QDoubleSpinBox()
            field.setRange(param.low, param.high)
            field.setSingleStep(param.step)
            field.setSuffix(param.suffix)
            field.setKeyboardTracking(False)
            field.setValue(value)
            field.setMinimumWidth(theme.px(110))
        changed = field.currentIndexChanged if isinstance(field, QComboBox) else field.valueChanged
        changed.connect(lambda *_: self.change())
        return field

    def step(self):
        params = {key: field.currentData() if isinstance(field, QComboBox) else field.value()
                  for key, field in self.fields.items()}
        if self.start['kind'] == 'blur':
            params['size'] += 1 - params['size'] % 2        # A mediana só existe para lados ímpares
        kept = self.start['params']
        if 'statistics' in kept and kept['reference'] == params['reference']:
            params['statistics'] = kept['statistics']
        return {**self.start, 'params': params, 'photo': self.photoCombo.currentData()}

    def update_note(self):
        self.noteLabel.setText(tr("Uma foto com tratamento diferente das outras pode ter a porosidade alterada."))
        self.noteLabel.setVisible(self.photoCombo.currentData() is not None and len(self.area.names()) > 1)

    # Prévia

    def change(self):
        self.wanted += 1
        self.effectLabel.setText(tr("Calculando…"))
        self.timer.start()

    def recipes(self):
        """(sem esta etapa, com ela), com as outras etapas da lista nas duas."""
        steps = self.area.steps
        first, last = steps[:self.index], steps[self.index + self.replace:]
        step = {**self.step(), 'on': True, 'off': []}       # Na prévia ela está sempre ligada, nesta foto
        if step['photo'] and self.replace and steps[self.index]['photo'] is None:
            # A cópia só vale aqui: as outras, como a referência de uma equalização, seguem a etapa de todas
            common = steps[self.index]
            first = [*first, {**common, 'off': [*common['off'], self.name]}]
        return self.area.recipe([*first, *last]), self.area.recipe([*first, step, *last])

    def compute(self):
        if self.running:
            return      # Ao terminar, receive() vê que há um pedido mais novo
        self.running, recipes, name, crop = self.wanted, self.recipes(), self.name, self.area.crop

        def work(number=self.running):
            try:
                result = [inside(to_uint8(r.run(name, r.plan(name)), r.bits), crop) for r in recipes]
            except Exception as error:
                result = error
            try:
                self.ready.emit(number, result)
            except RuntimeError:        # A janela já foi fechada
                pass

        threading.Thread(target=work, daemon=True).start()

    def receive(self, number_, result):
        self.running = 0
        if number_ != self.wanted:
            if not self.timer.isActive():
                self.compute()
            return
        if isinstance(result, Exception):
            self.images = None
            self.effectLabel.setText(tr("Não foi possível fazer a prévia:\n{error}", error=result))
            return
        self.images = result
        self.show_preview()
        self.effectLabel.setText(self.effect())

    def effect(self):
        """Quanto da foto fica abaixo do limiar antes e depois: é o que muda a porosidade."""
        before, after = self.images
        if self.start['kind'] == 'equalize' and self.fields['reference'].currentData() == self.name:
            return tr("Esta é a foto de referência: ela não muda. As outras ficam parecidas com ela.")
        limit = self.area.threshold_of(self.name)
        changed = float(np.mean(before != after) * 100)
        text = tr("Muda {share}% dos px.", share=number(changed, 2))
        if before.ndim == 2 and limit is not None:
            dark = [number(float(np.mean(image < limit) * 100), 3) for image in (before, after)]
            text = tr("Mais escuro que o limiar {limit} nesta foto: antes {before}%, depois {after}%.",
                      limit=limit, before=dark[0], after=dark[1]) + " " + text
        return text

    def show_preview(self):
        if self.images:
            with QSignalBlocker(self.view):
                self.view.set_pixmap(QPixmap.fromImage(to_qimage(self.images[0 if self.beforeCheck.isChecked() else 1])))

    def done(self, result):
        self.wanted += 1        # O que ainda está sendo calculado não interessa mais
        self.timer.stop()
        super().done(result)
