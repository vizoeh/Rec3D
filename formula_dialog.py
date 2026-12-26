"""Janela que cria, edita e escolhe as fórmulas de altura."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QDialog, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QPushButton, QVBoxLayout)

import theme
from height_formulas import KINDS, REMAINING, VICKERS, Formula, FormulaError
from i18n import mark, tr

EXPLANATIONS = {
    'remaining': mark("O que ainda resta da marca, como a profundidade de uma indentação. Diminui a cada polimento, "
                      "e a diferença entre duas fotos é o que foi removido."),
    'height': mark("A posição da foto, medida sempre a partir do mesmo ponto."),
    'removed': mark("O que saiu entre a foto anterior e esta. O programa soma tudo, e a primeira foto fica em 0."),
}


class FormulaDialog(QDialog):
    def __init__(self, formulas, current, unit, parent=None):
        """formulas: as do usuário. current: a que está em uso, ou None. unit: a das alturas, ou ""."""
        super().__init__(parent)
        self.setWindowTitle(tr("Fórmulas de altura"))
        self.resize(theme.px(720), theme.px(400))
        # Rascunhos (nome, conta, tipo), que podem estar incompletos enquanto são escritos
        self.drafts = [(tr(VICKERS.name), VICKERS.text, VICKERS.kind)] + [(f.name, f.text, f.kind) for f in formulas]

        layout = QVBoxLayout(self)
        body = QHBoxLayout()
        layout.addLayout(body)
        left = QVBoxLayout()
        self.list = QListWidget()
        self.list.setFixedWidth(theme.px(200))
        self.list.addItems([name for name, _, _ in self.drafts])
        left.addWidget(self.list)
        buttons = QHBoxLayout()
        self.newButton = QPushButton(tr("Nova"), clicked=lambda: self.add())
        self.deleteButton = QPushButton(tr("Apagar"), clicked=lambda: self.delete())
        buttons.addWidget(self.newButton)
        buttons.addWidget(self.deleteButton)
        left.addLayout(buttons)
        body.addLayout(left)

        form = QGridLayout()
        form.setColumnStretch(1, 1)
        self.nameEdit, self.textEdit, self.kindCombo = QLineEdit(), QLineEdit(), QComboBox()
        for kind, text in KINDS.items():
            self.kindCombo.addItem(tr(text), kind)
        for row, (label, widget) in enumerate(((tr("Nome"), self.nameEdit), (tr("Fórmula"), self.textEdit),
                                               (tr("O que ela calcula"), self.kindCombo))):
            form.addWidget(QLabel(label), row, 0)
            form.addWidget(widget, row, 1)
        self.kindLabel, self.statusLabel, self.helpLabel = QLabel(), QLabel(), QLabel()
        for label in (self.kindLabel, self.statusLabel, self.helpLabel):
            label.setWordWrap(True)
            label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.kindLabel.setObjectName('muted')
        self.helpLabel.setObjectName('muted')
        self.helpLabel.setText("\n\n".join((
            tr("Dê às medidas os nomes que quiser: d1, d2, largura. Cada nome vira um campo em todas as fotos."),
            tr("Contas: + - * / ^ e parênteses. Funções: sqrt, abs, min, max, mean, sin, cos e tan, com ângulos em "
               "graus. Separe os valores de uma função com ponto e vírgula: max(d1; d2)."),
            tr("As medidas de comprimento entram em {unit}, e o resultado sai em {unit}.", unit=unit) if unit else
            tr("As medidas de comprimento entram na unidade das alturas, e o resultado sai nela."))))
        form.addWidget(self.kindLabel, 3, 1)
        form.addWidget(self.statusLabel, 4, 1)
        form.addWidget(self.helpLabel, 5, 0, 1, 2)
        form.setRowStretch(6, 1)
        body.addLayout(form, stretch=1)

        bottom = QHBoxLayout()
        bottom.addStretch()
        bottom.addWidget(QPushButton(tr("Cancelar"), clicked=self.reject))
        self.useButton = QPushButton(tr("Usar esta fórmula"), clicked=self.accept)
        self.useButton.setObjectName('primary')
        self.useButton.setDefault(True)
        bottom.addWidget(self.useButton)
        layout.addLayout(bottom)

        self.list.currentRowChanged.connect(self.show_draft)
        self.nameEdit.textEdited.connect(self.edit)
        self.textEdit.textEdited.connect(self.edit)
        self.kindCombo.activated.connect(self.edit)
        self.list.setCurrentRow(1 + formulas.index(current) if current in formulas else 0)

    def add(self):
        names = {name for name, _, _ in self.drafts}
        number = next(n for n in range(1, len(names) + 2) if tr("Fórmula {n}", n=n) not in names)
        self.drafts.append((tr("Fórmula {n}", n=number), "", REMAINING))
        self.list.addItem(self.drafts[-1][0])
        self.list.setCurrentRow(len(self.drafts) - 1)
        self.textEdit.setFocus()

    def delete(self):
        row = self.list.currentRow()
        del self.drafts[row]
        self.list.takeItem(row)
        self.show_draft(self.list.currentRow())

    def show_draft(self, row):
        if not 0 <= row < len(self.drafts):
            return
        name, text, kind = self.drafts[row]
        self.nameEdit.setText(name)
        self.textEdit.setText(text)
        self.kindCombo.setCurrentIndex(self.kindCombo.findData(kind))
        editable = row > 0
        for widget in (self.nameEdit, self.textEdit, self.kindCombo, self.deleteButton):
            widget.setEnabled(editable)
        self.check()

    def edit(self, *_):
        row = self.list.currentRow()
        self.drafts[row] = (self.nameEdit.text().strip(), self.textEdit.text().strip(), self.kindCombo.currentData())
        self.list.item(row).setText(self.drafts[row][0])
        self.check()

    def problem(self, row):
        """O que falta na fórmula da linha, ou None."""
        name, text, kind = self.drafts[row]
        if not name:
            return tr("Dê um nome à fórmula.")
        if [draft[0] for draft in self.drafts].count(name) > 1:
            return tr("Já existe uma fórmula com este nome.")
        try:
            Formula(name, text, kind)
        except FormulaError as error:
            return str(error)
        return None

    def check(self):
        row = self.list.currentRow()
        self.kindLabel.setText(tr(EXPLANATIONS[self.drafts[row][2]]))
        problem = self.problem(row)
        self.statusLabel.setObjectName('warning' if problem else '')
        self.statusLabel.style().polish(self.statusLabel)
        if problem:
            self.statusLabel.setText(problem)
        else:
            names = Formula(*self.drafts[row]).variables
            self.statusLabel.setText(tr("Em cada foto: {names}", names=", ".join(names)))
            # Uma fórmula incompleta fora da tela também impediria salvar
            other = next((i for i in range(1, len(self.drafts)) if self.problem(i)), None)
            if other is not None:
                problem = self.problem(other)
                self.statusLabel.setText(tr("Falta corrigir “{name}”: {problem}",
                                            name=self.drafts[other][0], problem=problem))
        self.useButton.setEnabled(not problem)

    def result_formulas(self):
        """(fórmulas do usuário, a escolhida)"""
        formulas = [Formula(*draft) for draft in self.drafts[1:]]
        return formulas, [VICKERS, *formulas][self.list.currentRow()]
