"""Tabela com todas as medidas e resultados das funções, uma linha por foto."""
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QHBoxLayout, QLabel, QPushButton, QTableWidget,
                               QTableWidgetItem, QVBoxLayout)

import theme
from formatting import shown
from functions import OWN
from i18n import tr


class ValuesTable(QDialog):
    def __init__(self, area, parent=None):
        super().__init__(parent)
        self.area = area
        self.setWindowTitle(tr("Medidas e funções"))
        self.resize(theme.px(860), theme.px(560))
        layout = QVBoxLayout(self)
        note = QLabel(tr("Clique duas vezes em uma medida para digitar outro valor. Os resultados mudam junto."))
        note.setObjectName('muted')
        note.setWordWrap(True)
        layout.addWidget(note)
        self.table = QTableWidget()
        self.table.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed
                                   | QAbstractItemView.AnyKeyPressed)
        self.table.verticalHeader().setVisible(False)
        self.table.itemChanged.connect(self.edit)
        layout.addWidget(self.table, stretch=1)
        self.projectLabel = QLabel()
        self.projectLabel.setTextFormat(Qt.PlainText)
        self.projectLabel.setWordWrap(True)
        self.projectLabel.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.projectLabel)
        buttons = QHBoxLayout()
        self.exportButton = QPushButton(tr("Exportar CSV…"), clicked=lambda: area.export_csv())
        buttons.addWidget(self.exportButton)
        buttons.addStretch()
        close = QPushButton(tr("Fechar"), clicked=self.accept)
        close.setDefault(True)
        buttons.addWidget(close)
        layout.addLayout(buttons)
        self.fill()
        self.table.resizeColumnsToContents()

    def fill(self):
        area, evaluator = self.area, self.area.evaluator()
        self.columns = area.table_columns()
        self.table.blockSignals(True)
        self.table.setRowCount(len(evaluator.names))
        self.table.setColumnCount(len(self.columns) + 2)
        unit = area.height_unit()
        self.table.setHorizontalHeaderLabels([tr("Imagem"), tr("Altura ({unit})", unit=unit) if unit else tr("Altura"),
                                              *(title for _, title in self.columns)])
        for i, (name, height) in enumerate(zip(evaluator.names, area.height_texts())):
            self._put(i, 0, Path(name).stem)
            self._put(i, 1, height)
            for column, (key, _) in enumerate(self.columns, 2):
                value, error = area.table_cell(evaluator, i, key)
                measured = isinstance(key, tuple)
                text = area.value_text(name, key) if measured and (value or error) else shown(value) if value else ""
                editable = measured and (key[0] == OWN or area.photo_entry(name)['switched'])
                self._put(i, column, text or ("–" if error else ""), error, editable)
        self.table.blockSignals(False)
        lines = []
        for function, value, error, partial in area.project_results():
            line = f"{function.name} = {shown(value) if value else error}"
            for label, (used, total) in partial.items():
                line += "  " + tr("({label}: {used} de {total} fotos)", label=label, used=used, total=total)
            lines.append(line)
        self.projectLabel.setText("\n".join(lines))
        self.projectLabel.setVisible(bool(lines))

    def _put(self, row, column, text, error=None, editable=False):
        item = self.table.item(row, column)
        if item is None:
            item = QTableWidgetItem()
            self.table.setItem(row, column, item)
        item.setText(text)
        item.setTextAlignment(Qt.AlignVCenter | (Qt.AlignRight if column else Qt.AlignLeft))
        item.setToolTip(error or "")
        item.setForeground(QBrush(QColor(theme.current.warning if error else theme.current.text)))
        item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | (Qt.ItemIsEditable if editable else Qt.NoItemFlags))

    def edit(self, item):
        area, name = self.area, self.area.names()[item.row()]
        key, _ = self.columns[item.column() - 2]
        text = item.text().strip()
        if text != area.value_text(name, key) and area.type_value(name, key, text):
            area.on_heights_changed()
        self.fill()
