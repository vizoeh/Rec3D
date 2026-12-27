"""Janela que edita ou digita uma medida com nome, e o campo de nome com sugestões."""
from PySide6.QtCore import QStringListModel, Qt, QTimer
from PySide6.QtWidgets import QComboBox, QCompleter, QDialog, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout

import theme
from expressions import FormulaError, check_name
from formatting import parse_height
from functions import DEFAULT_UNIT, UNITS, Measure
from i18n import tr


def unit_combo(empty):
    """Escolha de unidade. empty: texto da opção sem unidade."""
    combo = QComboBox()
    combo.addItem(empty, "")
    for unit in UNITS:
        combo.addItem(unit, unit)
    return combo


class NameEdit(QLineEdit):
    """Campo que sugere nomes já usados no projeto, ao digitar ou ao clicar nele vazio."""

    def __init__(self, text=""):
        super().__init__(text)
        self.names = QStringListModel(self)
        completer = QCompleter(self.names, self)
        completer.setCaseSensitivity(Qt.CaseInsensitive)
        # Escolher na lista vale como Enter. O texto só entra no campo depois do sinal
        completer.activated.connect(lambda _: QTimer.singleShot(0, self, self.editingFinished.emit))
        self.setCompleter(completer)

    def suggest(self, names):
        self.names.setStringList(list(names))

    def mousePressEvent(self, event):
        super().mousePressEvent(event)
        if not self.text() and self.names.rowCount() and not self.isReadOnly():
            self.completer().setCompletionPrefix("")
            self.completer().complete()


class MeasureDialog(QDialog):
    def __init__(self, taken, current=None, parent=None, existing=()):
        """
        taken: nomes que não podem ser usados. current: a medida a editar, ou None para digitar uma.
        existing: medidas do projeto que podem ser escolhidas em vez de criar outra.
        """
        super().__init__(parent)
        self.setWindowTitle(tr("Medida {name}", name=current.name) if current else tr("Digitar uma medida"))
        self.setMinimumWidth(theme.px(440))
        self.taken, self.existing, self.deleted = taken, {m.name: m for m in existing}, False
        layout = QVBoxLayout(self)
        form = QGridLayout()
        form.setColumnStretch(1, 1)
        if existing:
            self.nameCombo = QComboBox()
            self.nameCombo.setEditable(True)
            self.nameCombo.addItems(list(self.existing))
            self.nameEdit = self.nameCombo.lineEdit()
        else:
            self.nameCombo, self.nameEdit = None, QLineEdit(current.name if current else "")
        self.nameEdit.setPlaceholderText(tr("d1, largura, NM…"))
        self.unitCombo = unit_combo(tr("sem unidade"))
        self.unitCombo.setCurrentIndex(self.unitCombo.findData(current.unit if current else DEFAULT_UNIT))
        self.descriptionEdit = QLineEdit(current.description if current else "")
        self.descriptionEdit.setPlaceholderText(tr("Opcional"))
        rows = [(tr("Nome"), self.nameCombo or self.nameEdit), (tr("Unidade"), self.unitCombo),
                (tr("Descrição"), self.descriptionEdit)]
        self.valueEdit = None if current else QLineEdit()
        if self.valueEdit:
            rows.insert(1, (tr("Valor"), self.valueEdit))
            self.valueEdit.textChanged.connect(self.check)
        for row, (label, widget) in enumerate(rows):
            form.addWidget(QLabel(label), row, 0)
            form.addWidget(widget, row, 1)
        layout.addLayout(form)
        self.statusLabel, note = QLabel(), QLabel(tr(
            "O nome, a unidade e a descrição são os mesmos em todas as fotos que têm esta medida. As medidas feitas sobre a foto são convertidas para esta unidade. "
            "As digitadas ficam com o mesmo número."))
        self.statusLabel.setObjectName('warning')
        note.setObjectName('muted')
        for label in (self.statusLabel, note):
            label.setWordWrap(True)
            layout.addWidget(label)

        buttons = QHBoxLayout()
        if current:
            self.deleteButton = QPushButton(tr("Apagar medida"), clicked=self.delete)
            self.deleteButton.setAutoDefault(False)
            buttons.addWidget(self.deleteButton)
        buttons.addStretch()
        buttons.addWidget(QPushButton(tr("Cancelar"), clicked=self.reject))
        self.okButton = QPushButton(tr("Salvar") if current else tr("Adicionar"), clicked=self.accept)
        self.okButton.setObjectName('primary')
        self.okButton.setDefault(True)
        buttons.addWidget(self.okButton)
        layout.addLayout(buttons)
        self.nameEdit.textChanged.connect(self.check)
        self.check()
        self.nameEdit.setFocus()
        self.nameEdit.selectAll()

    def check(self):
        name = self.nameEdit.text().strip()
        known = self.existing.get(name)
        if known:
            self.unitCombo.setCurrentIndex(self.unitCombo.findData(known.unit))
            self.descriptionEdit.setText(known.description)
        self.unitCombo.setEnabled(not known)
        self.descriptionEdit.setEnabled(not known)
        problem = ""
        try:
            check_name(name)
            if name in self.taken:
                problem = tr("Já existe uma medida ou função chamada {name}.", name=name)
        except FormulaError as error:
            problem = str(error)
        self.statusLabel.setText(problem if name else "")
        self.statusLabel.setVisible(bool(problem and name))
        self.okButton.setEnabled(not problem and (self.valueEdit is None or self.value_text() is not None))

    def value_text(self):
        """O valor digitado, ou None se não é um número."""
        text = self.valueEdit.text().strip()
        try:
            return text if parse_height(text) is not None else None
        except ValueError:
            return None

    def delete(self):
        self.deleted = True
        self.accept()

    def measure(self):
        name = self.nameEdit.text().strip()
        return self.existing.get(name) or Measure(name, self.unitCombo.currentData(), self.descriptionEdit.text().strip())
