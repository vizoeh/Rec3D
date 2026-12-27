"""Peças dos painéis da direita, iguais nas áreas Imagens e Volume."""
from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import QDoubleSpinBox, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

import pointer
import theme


class PanelMixin:
    def _button(self, text, slot, tip="", name=""):
        button = QPushButton(text)
        button.clicked.connect(lambda: slot())
        button.setToolTip(tip)
        button.setObjectName(name)
        pointer.make_clickable(button)
        return button

    def _trash_button(self, slot, tip):
        """Botão vermelho de apagar. Quem usa pergunta antes de apagar."""
        button = self._button("", slot, tip, 'trash')
        button.setAccessibleName(tip)
        button.setIcon(theme.trash_icon(theme.px(16)))
        button.setIconSize(QSize(theme.px(16), theme.px(16)))
        button.setFixedSize(theme.px(26), theme.px(26))
        return button

    def _section(self, column, title):
        frame = QFrame()
        frame.setObjectName('section')
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(theme.px(16), theme.px(11), theme.px(16), theme.px(12))
        layout.setSpacing(theme.px(7))
        label = QLabel(title)
        label.setObjectName('title')
        layout.addWidget(label)
        column.addWidget(frame)
        return layout

    def _row(self, layout, *widgets, stretch=False):
        row = QHBoxLayout()
        row.setSpacing(theme.px(8))
        for widget in widgets:
            row.addWidget(QLabel(widget) if isinstance(widget, str) else widget, stretch=int(stretch))
        layout.addLayout(row)

    def _value(self, layout, title):
        """Linha 'título: valor' que só mostra. Devolve o QLabel do valor."""
        value = QLabel()
        value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self._row(layout, title, value)
        return value

    def _note(self, layout, name='muted'):
        note = QLabel()
        note.setObjectName(name)
        note.setWordWrap(True)
        layout.addWidget(note)
        return note


class NumberSpin(QDoubleSpinBox):
    """Campo de número sem zeros sobrando: 100 em vez de 100,000."""

    def textFromValue(self, value):
        text = super().textFromValue(value)
        point = self.locale().decimalPoint()
        return text.rstrip('0').rstrip(point) if point in text else text
