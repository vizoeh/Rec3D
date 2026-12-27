"""Janela que cria ou edita um valor: uma conta com funções e medidas, e um nome para o resultado."""
import html
import re

from PySide6.QtCore import QEvent, QRect, QStringListModel, Qt
from PySide6.QtWidgets import (QCheckBox, QCompleter, QDialog, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                               QToolTip, QVBoxLayout)

import theme
from expressions import NAME, FormulaError, check_name
from formatting import shown
from functions import Evaluator, Value, explain
from i18n import tr


def tip(written, description):
    """Dica de uma função: como se escreve, com os argumentos, e a descrição."""
    return f"<b>{html.escape(written)}</b><br>{html.escape(description or tr('Sem descrição.'))}"


class ExpressionEdit(QLineEdit):
    """
    Campo de uma conta. Sugere os nomes ao digitar, e parar o mouse sobre um deles mostra o que é.

    functions e measures: listas de Function e de Measure.
    """

    def __init__(self, text, functions, measures):
        super().__init__(text)
        self.functions, self.measures = functions, measures
        self.words = QCompleter(QStringListModel([f.name for f in functions] + [m.name for m in measures], self), self)
        self.words.setCaseSensitivity(Qt.CaseInsensitive)
        self.words.setWidget(self)      # E não setCompleter, que trocaria a conta inteira
        self.words.activated.connect(self.put_word)
        self.textEdited.connect(self.suggest)

    def typed_word(self):
        """O começo de nome logo antes do cursor."""
        return re.search(r'(?:[^\W\d]\w*)?$', self.text()[:self.cursorPosition()]).group()

    def suggest(self, *_):
        word = self.typed_word()
        self.words.setCompletionPrefix(word)
        found = [self.words.completionModel().index(i, 0).data() for i in range(self.words.completionCount())]
        if word and found and found != [word]:
            self.words.complete()
        else:
            self.words.popup().hide()

    def put_word(self, name):
        """Troca o começo digitado pelo nome. Em uma função com argumentos, o cursor fica entre os parênteses."""
        self.setSelection(self.cursorPosition() - len(self.typed_word()), len(self.typed_word()))
        opened = self.text()[self.selectionEnd():].lstrip().startswith('(')
        if not opened and any(f.name == name and f.arguments for f in self.functions):
            self.insert(f"{name}()")
            self.cursorBackward(False)
        else:
            self.insert(name)

    def mousePressEvent(self, event):
        super().mousePressEvent(event)
        if not self.text() and self.functions:
            self.words.setCompletionPrefix("")
            self.words.complete()

    def word_at(self, x):
        """(nome, área dele na tela) sob a posição x do campo, ou None."""
        text, width = self.text(), self.fontMetrics().horizontalAdvance
        start = self.cursorRect().center().x() - width(text[:self.cursorPosition()])
        for word in NAME.finditer(text):
            left, right = start + width(text[:word.start()]), start + width(text[:word.end()])
            if left <= x < right:
                return word.group(), QRect(left, 0, right - left, self.height())
        return None

    def event(self, event):
        if event.type() == QEvent.ToolTip:
            found = self.word_at(event.pos().x())
            known = found and explain(found[0], self.functions, self.measures)
            if known:
                QToolTip.showText(event.globalPos(), tip(*known), self, found[1])
            else:
                QToolTip.hideText()
            return True
        return super().event(event)


class ValueDialog(QDialog):
    def __init__(self, area, current=None, parent=None):
        """current: o Value a editar, ou None para criar."""
        super().__init__(parent)
        self.area, self.current, self.photo = area, current, area.current_name()
        self.setWindowTitle(tr("Valor {name}", name=current.name) if current else tr("Novo valor"))
        self.setMinimumWidth(theme.px(440))
        layout = QVBoxLayout(self)
        form = QGridLayout()
        form.setColumnStretch(1, 1)
        self.functions = area.available_functions()
        self.textEdit = ExpressionEdit(current.text if current else "", self.functions, area.measures)
        example = next((f"{f.name}({'; '.join(f.arguments)})" for f in self.functions if f.arguments), "(d1 + d2) / 14")
        self.textEdit.setPlaceholderText(tr("Exemplo: {text}", text=f"{example} * 3"))
        self.nameEdit = QLineEdit(current.name if current else "")
        self.nameEdit.setPlaceholderText(tr("prof1, desgaste…"))
        self.suggested = ""         # Nome que o programa pôs e que ainda pode trocar
        form.addWidget(QLabel(tr("Função")), 0, 0)
        form.addWidget(self.textEdit, 0, 1)
        form.addWidget(QLabel(tr("Nome")), 1, 0)
        form.addWidget(self.nameEdit, 1, 1)
        layout.addLayout(form)
        self.globalCheck = QCheckBox(tr("Global: em todas as fotos"))
        self.globalCheck.setChecked(bool(current) and current.photo is None)
        layout.addWidget(self.globalCheck)
        note = QLabel(tr("Cada foto calcula o seu resultado, com as medidas dela que têm os mesmos nomes."))
        note.setObjectName('muted')
        self.statusLabel = QLabel()
        self.statusLabel.setTextFormat(Qt.PlainText)
        for label in (note, self.statusLabel):
            label.setWordWrap(True)
            layout.addWidget(label)
        buttons = QHBoxLayout()
        buttons.addStretch()
        buttons.addWidget(QPushButton(tr("Cancelar"), clicked=self.reject, autoDefault=False))
        self.okButton = QPushButton(tr("Salvar") if current else tr("Criar"), clicked=self.accept)
        self.okButton.setObjectName('primary')
        self.okButton.setDefault(True)
        buttons.addWidget(self.okButton)
        layout.addLayout(buttons)

        self.textEdit.textChanged.connect(self.change_text)
        self.nameEdit.textChanged.connect(self.check)
        self.globalCheck.toggled.connect(self.check)
        self.change_text()
        self.textEdit.setFocus()

    def suggest_name(self):
        """Enquanto o usuário não escolhe um nome, ele vem da primeira função da conta."""
        if self.nameEdit.text() not in ("", self.suggested):
            return
        names = {f.name for f in self.functions}
        base = next((word for word in NAME.findall(self.textEdit.text()) if word in names), tr("valor"))
        taken, n = self.area.value_names() | self.area.taken_names(), 1
        while f"{base}{n}" in taken:
            n += 1
        self.suggested = f"{base}{n}"
        self.nameEdit.setText(self.suggested)

    def change_text(self, *_):
        self.suggest_name()
        self.check()

    def value(self):
        return Value(self.nameEdit.text().strip(), self.textEdit.text().strip(),
                     None if self.globalCheck.isChecked() else self.photo)

    def check(self, *_):
        value, problem, result = self.value(), "", ""
        if value.text:
            problem = self.name_problem(value)
            if not problem:
                registry = self.area.registry_for(value)
                try:
                    registry.compile(value.text)
                except FormulaError as error:
                    problem = str(error)
                else:
                    evaluator = Evaluator(registry, self.area)
                    found, reason = evaluator.attempt_value(value, evaluator.names.index(self.photo))
                    result = f"= {shown(found)}" if found else reason
                    new = [name for name in registry.measures if name not in self.area.registry.measures]
                    if new:
                        result += "\n" + tr("Medidas que ainda não existem e serão criadas: {names}", names=", ".join(new))
        self.statusLabel.setText(problem or result)
        self.statusLabel.setObjectName('warning' if problem else '')
        self.statusLabel.style().unpolish(self.statusLabel)
        self.statusLabel.style().polish(self.statusLabel)
        self.okButton.setEnabled(bool(value.text) and not problem)

    def name_problem(self, value):
        try:
            check_name(value.name)
        except FormulaError as error:
            return str(error)
        return self.area.value_clash(value, self.current)
