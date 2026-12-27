"""Janela que cria e edita as funções do projeto e da biblioteca."""
import re
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QGridLayout, QHBoxLayout, QHeaderView,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit, QPushButton,
                               QTableWidget, QTableWidgetItem, QTreeWidget, QTreeWidgetItem, QVBoxLayout)

import function_library
import theme
from expressions import FormulaError, check_name, rename
from formatting import shown
from functions import (CONSTANT, PHOTO, REFERENCE, TYPE_NOTES, TYPES, Evaluator, Function, Measure, Registry,
                       with_dependencies)
from i18n import tr
from measure_dialog import unit_combo

WAIT = 150      # ms sem digitar até refazer os resultados


class FunctionDialog(QDialog):
    """
    project, measures e height_function são rascunhos: quem abriu a janela os lê se ela foi aceita.
    A biblioteca muda na hora, porque vale também para os outros projetos.
    """

    def __init__(self, area, parent=None):
        super().__init__(parent)
        self.area = area
        self._loading, self._named = False, {}
        self.project, self.measures = list(area.functions), list(area.measures)
        self.height_function = area.height_function
        self.library = function_library.load()
        self.renamed = []               # [(nome antigo, novo)] das funções, na ordem em que mudaram
        self.row = None                 # Função do projeto sendo editada
        self.setWindowTitle(tr("Funções"))
        self.resize(theme.px(1040), theme.px(660))

        layout = QVBoxLayout(self)
        body = QHBoxLayout()
        body.setSpacing(theme.px(14))
        layout.addLayout(body, stretch=1)
        body.addLayout(self._build_list())
        body.addLayout(self._build_form(), stretch=1)
        body.addLayout(self._build_reference())

        bottom = QHBoxLayout()
        self.problemLabel = QLabel()
        self.problemLabel.setObjectName('warning')
        self.problemLabel.setWordWrap(True)
        bottom.addWidget(self.problemLabel, stretch=1)
        bottom.addWidget(QPushButton(tr("Cancelar"), clicked=self.reject, autoDefault=False))
        self.saveButton = QPushButton(tr("Salvar"), clicked=self.accept, autoDefault=False)
        self.saveButton.setObjectName('primary')
        bottom.addWidget(self.saveButton)
        layout.addLayout(bottom)

        self.timer = QTimer(self, singleShot=True, interval=WAIT)
        self.timer.timeout.connect(self.check)
        self.fill_list()
        self.fill_reference()
        self.select(self.height_function or (self.project[0].name if self.project else None))

    # Construção

    def _button(self, text, slot, tip=""):
        button = QPushButton(text, autoDefault=False)       # Enter em um campo não aciona um botão
        button.clicked.connect(lambda: slot())
        button.setToolTip(tip)
        return button

    def _build_list(self):
        column = QVBoxLayout()
        self.list = QListWidget()
        self.list.setFixedWidth(theme.px(200))
        self.list.currentItemChanged.connect(lambda *_: self.show_current())
        column.addWidget(self.list)
        buttons = QHBoxLayout()
        self.newButton = self._button(tr("Nova"), self.add)
        self.deleteButton = self._button(tr("Apagar"), self.delete)
        buttons.addWidget(self.newButton)
        buttons.addWidget(self.deleteButton)
        column.addLayout(buttons)
        return column

    def _build_form(self):
        column = QVBoxLayout()
        form = QGridLayout()
        form.setColumnStretch(1, 1)
        self.nameEdit, self.descriptionEdit, self.argumentsEdit = QLineEdit(), QLineEdit(), QLineEdit()
        self.descriptionEdit.setPlaceholderText(tr("Opcional"))
        self.argumentsEdit.setPlaceholderText(tr("Opcional: a; b"))
        self.argumentsEdit.setToolTip(tr(
            "Com argumentos, a função é usada dentro de outra: vickers(d1; d2).\nAssim, ela serve para medidas com qualquer nome."))
        self.typeCombo = QComboBox()
        for i, (kind, text) in enumerate(TYPES.items()):
            self.typeCombo.addItem(tr(text), kind)
            self.typeCombo.setItemData(i, tr(TYPE_NOTES[kind]), Qt.ToolTipRole)
        self.unitCombo = unit_combo(tr("a das medidas"))
        self.unitCombo.setToolTip(tr("Unidade do resultado. Entre unidades de comprimento, o programa converte."))
        self.argumentsLabel = QLabel(tr("Argumentos"))
        for row, (label, widget) in enumerate((
                (QLabel(tr("Nome")), self.nameEdit), (QLabel(tr("Descrição")), self.descriptionEdit),
                (QLabel(tr("Tipo")), self.typeCombo), (self.argumentsLabel, self.argumentsEdit),
                (QLabel(tr("Unidade")), self.unitCombo))):
            form.addWidget(label, row, 0)
            form.addWidget(widget, row, 1)
        column.addLayout(form)
        self.typeLabel = QLabel()
        self.typeLabel.setObjectName('muted')
        self.typeLabel.setWordWrap(True)
        column.addWidget(self.typeLabel)
        self.textEdit = QPlainTextEdit()
        font = QFontDatabase.systemFont(QFontDatabase.FixedFont)
        font.setPixelSize(theme.px(15))
        self.textEdit.setFont(font)
        self.textEdit.setTabChangesFocus(True)
        self.textEdit.setPlaceholderText(tr("(d1 + d2) / 14"))
        column.addWidget(self.textEdit, stretch=2)
        self.statusLabel = QLabel()
        self.statusLabel.setWordWrap(True)
        self.statusLabel.setTextFormat(Qt.PlainText)
        self.statusLabel.setTextInteractionFlags(Qt.TextSelectableByMouse)
        column.addWidget(self.statusLabel)
        self.measuresButton = self._button("", self.create_measures)
        column.addWidget(self.measuresButton)
        self.results = QTableWidget(0, 2)
        self.results.setHorizontalHeaderLabels([tr("Imagem"), tr("Resultado")])
        self.results.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.results.verticalHeader().setVisible(False)
        self.results.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.results.setSelectionMode(QAbstractItemView.NoSelection)
        column.addWidget(self.results, stretch=2)
        self.heightCheck = QCheckBox(tr("Usar como altura das fotos"))
        self.heightCheck.clicked.connect(self.use_as_height)
        column.addWidget(self.heightCheck)
        row = QHBoxLayout()
        self.libraryLabel = QLabel()
        self.libraryLabel.setObjectName('muted')
        self.libraryLabel.setWordWrap(True)
        row.addWidget(self.libraryLabel, stretch=1)
        self.takeButton = self._button("", self.take_from_library)
        self.shareButton = self._button(tr("Salvar na biblioteca"), self.save_to_library, tr(
            "Guarda a função para os outros projetos, em Documentos/Rec3D/CustomFunctions."))
        row.addWidget(self.takeButton)
        row.addWidget(self.shareButton)
        column.addLayout(row)

        self.nameEdit.editingFinished.connect(self.finish_name)
        self.nameEdit.textEdited.connect(self.edit)
        self.descriptionEdit.textEdited.connect(self.edit)
        self.argumentsEdit.textEdited.connect(self.edit)
        self.typeCombo.activated.connect(self.edit)
        self.unitCombo.activated.connect(self.edit)
        self.textEdit.textChanged.connect(self.edit)
        return column

    def _build_reference(self):
        column = QVBoxLayout()
        column.addWidget(QLabel(tr("Clique duas vezes para inserir")))
        self.reference = QTreeWidget()
        self.reference.setHeaderHidden(True)
        self.reference.setFixedWidth(theme.px(230))
        self.reference.itemDoubleClicked.connect(lambda item, _: self.insert(item.data(0, Qt.UserRole)))
        self.reference.currentItemChanged.connect(
            lambda item, _: self.descriptionLabel.setText(item.toolTip(0) if item else ""))
        column.addWidget(self.reference)
        self.descriptionLabel = QLabel()
        self.descriptionLabel.setObjectName('muted')
        self.descriptionLabel.setWordWrap(True)
        self.descriptionLabel.setTextFormat(Qt.PlainText)
        self.descriptionLabel.setFixedWidth(theme.px(230))
        self.descriptionLabel.setMinimumHeight(theme.px(52))
        self.descriptionLabel.setAlignment(Qt.AlignTop)
        column.addWidget(self.descriptionLabel)
        return column

    # Lista da esquerda

    def only_library(self):
        """Funções da biblioteca que não estão no projeto."""
        own = {f.name for f in self.project}
        return [f for f in self.library if f.name not in own]

    def fill_list(self):
        self.list.blockSignals(True)
        self.list.clear()
        for title, source, functions in ((tr("Neste projeto"), 'project', self.project),
                                         (tr("Na biblioteca"), 'library', self.only_library())):
            header = QListWidgetItem(title if functions else tr("{title}: nenhuma", title=title))
            header.setFlags(Qt.NoItemFlags)
            self.list.addItem(header)
            for i, function in enumerate(functions):
                item = QListWidgetItem(f"   {function.name}")
                # O nome de uma do projeto muda enquanto é digitado
                item.setData(Qt.UserRole, (source, i if source == 'project' else function.name))
                item.setToolTip(function.description)
                self.list.addItem(item)
        self.list.blockSignals(False)

    def select(self, name):
        """Mostra a função com esse nome, ou nenhuma."""
        for i in range(self.list.count()):
            if self.list.item(i).data(Qt.UserRole) and self._listed(self.list.item(i)).name == name:
                self.list.setCurrentRow(i)
                break
        self.show_current()

    def _listed(self, item):
        source, key = item.data(Qt.UserRole)
        return self.project[key] if source == 'project' else next(f for f in self.library if f.name == key)

    def current(self):
        """(função mostrada ou None, se ela é do projeto)"""
        item = self.list.currentItem()
        if item is None or not item.data(Qt.UserRole):
            return None, False
        return self._listed(item), item.data(Qt.UserRole)[0] == 'project'

    def show_current(self):
        function, own = self.current()
        self.row = self.list.currentItem().data(Qt.UserRole)[1] if own else None
        shown_function = function or Function("", "")
        self._loading = True
        self.nameEdit.setText(shown_function.name)
        self.descriptionEdit.setText(shown_function.description)
        self.argumentsEdit.setText("; ".join(shown_function.arguments))
        self.typeCombo.setCurrentIndex(self.typeCombo.findData(shown_function.type))
        self.unitCombo.setCurrentIndex(self.unitCombo.findData(shown_function.unit))
        self.textEdit.setPlainText(shown_function.text)
        self._loading = False
        for widget in (self.nameEdit, self.descriptionEdit, self.argumentsEdit, self.typeCombo, self.unitCombo):
            widget.setEnabled(own)
        self.textEdit.setReadOnly(not own)
        self.deleteButton.setEnabled(function is not None)
        self.check()

    # Edição

    def taken_names(self):
        return {f.name for f in self.project} | {m.name for m in self.measures}

    def add(self):
        taken, n = self.taken_names() | {f.name for f in self.library}, 1
        while tr("funcao_{n}", n=n) in taken:
            n += 1
        name = tr("funcao_{n}", n=n)
        self.project.append(Function(name, ""))
        self.fill_list()
        self.fill_reference()
        self.select(name)
        self.nameEdit.setFocus()
        self.nameEdit.selectAll()

    def delete(self):
        function, own = self.current()
        if own:
            self.project.remove(function)
            if self.height_function == function.name:
                self.height_function = None
        else:
            answer = QMessageBox.question(self, tr("Apagar da biblioteca"), tr(
                "Apagar {name} da biblioteca? Os projetos que já usam a função continuam com a cópia deles.",
                name=function.name), QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel)
            if answer != QMessageBox.Yes or not self._change_library(lambda: function_library.delete(function.name)):
                return
        self.fill_list()
        self.fill_reference()
        self.select(self.project[0].name if self.project else None)

    def edit(self, *_):
        """Passa os campos para o rascunho."""
        if self._loading or self.row is None:
            return
        arguments = tuple(a.strip() for a in re.split(r'[;,]', self.argumentsEdit.text()) if a.strip())
        kind, old = self.typeCombo.currentData(), self.project[self.row]
        new = Function(self.nameEdit.text().strip(), self.textEdit.toPlainText(), kind,
                       () if kind == CONSTANT else arguments, self.unitCombo.currentData(), self.descriptionEdit.text().strip())
        self.project[self.row] = new
        if self.height_function == old.name:
            self.height_function = new.name if new.type == PHOTO and not new.arguments else None
        if old.name != new.name:
            self.list.currentItem().setText(f"   {new.name}")
        self.timer.start()

    def finish_name(self):
        """As outras funções acompanham o nome novo, quando ele fica pronto."""
        if self.row is None or self.name_problem(self.row):
            return
        new = self.project[self.row].name
        old = self._named.get(self.row, new)
        if old != new:
            self.project = [replace(f, text=rename(f.text, f.arguments, old, new)) for f in self.project]
            self._named[self.row] = new
            self.renamed.append((old, new))
            self._loading = True
            self.textEdit.setPlainText(self.project[self.row].text)
            self._loading = False
            self.fill_reference()
            self.check()

    def name_problem(self, row):
        name = self.project[row].name
        try:
            check_name(name)
        except FormulaError as error:
            return str(error)
        if name in {m.name for m in self.measures} or [f.name for f in self.project].count(name) > 1:
            return tr("Já existe uma medida ou função chamada {name}.", name=name)
        return None

    def create_measures(self):
        """Cria as medidas que a função usa e que não existem."""
        self.measures += [Measure(name) for name in self.missing]
        self.fill_reference()
        self.check()

    def use_as_height(self, checked):
        function, _ = self.current()
        self.height_function = function.name if checked else None
        self.check()

    # Resultados

    def registry(self, extra=()):
        return Registry([*self.project, *extra], self.measures, self.height_function)

    def check(self):
        """Confere a função mostrada e calcula os resultados com as medidas de agora."""
        self.timer.stop()
        function, own = self.current()
        extra = () if own or function is None else with_dependencies(function.name, self.project, self.library)
        registry = self.registry(extra)
        self.missing = []
        if function is not None:
            for name in registry.unknown(function.name):
                try:
                    check_name(name)
                    self.missing.append(name)
                except FormulaError:
                    pass
        self.measuresButton.setVisible(own and bool(self.missing))
        self.measuresButton.setText(tr("Criar medida: {names}", names=", ".join(self.missing)))
        self.typeLabel.setText(tr(TYPE_NOTES[self.typeCombo.currentData()]))
        constant = self.typeCombo.currentData() == CONSTANT
        self.argumentsLabel.setVisible(not constant)
        self.argumentsEdit.setVisible(not constant)
        text, problem = self.show_results(function, registry)
        self.statusLabel.setText(text)
        self.statusLabel.setObjectName('warning' if problem else '')
        self.statusLabel.style().unpolish(self.statusLabel)
        self.statusLabel.style().polish(self.statusLabel)
        usable = own and function.type == PHOTO and not function.arguments
        self.heightCheck.setVisible(usable)
        self.heightCheck.setChecked(usable and self.height_function == function.name)
        self.update_library(function, own)

        # Só o nome impede de salvar: uma função por terminar mostra o erro dela onde for usada
        wrong = next((i for i in range(len(self.project)) if self.name_problem(i)), None)
        self.problemLabel.setText("" if wrong is None else self.name_problem(wrong))
        self.saveButton.setEnabled(wrong is None)

    def show_results(self, function, registry):
        """Preenche a tabela de resultados. Devolve (texto da situação, se é um problema)."""
        self.results.setVisible(False)
        if function is None:
            return tr("Clique em Nova para criar uma função."), False
        error = registry.errors.get(function.name)
        if error:
            return error, True
        if function.arguments:
            return tr("Use dentro de outra função: {name}({arguments}).", name=function.name,
                      arguments="; ".join(function.arguments)), False
        evaluator = Evaluator(registry, self.area)
        if function.type != PHOTO:
            try:
                value = evaluator.result(function.name)
            except FormulaError as e:
                return str(e), True
            partial = [tr("({label}: {used} de {total} fotos)", label=label, used=used, total=total)
                       for label, (used, total) in evaluator.partial.items()]
            return "  ".join((f"= {shown(value)}", *partial)), False
        if not evaluator.names:
            return tr("Abra as fotos para ver os resultados."), False
        self.results.setVisible(True)
        self.results.setRowCount(len(evaluator.names))
        count = 0
        for i, name in enumerate(evaluator.names):
            evaluator.fresh()
            value, error = evaluator.attempt(function.name, i)
            count += value is not None
            for column, text in enumerate((Path(name).stem, shown(value) if value else error)):
                self.results.setItem(i, column, QTableWidgetItem(text))
        return tr("{n} de {total} fotos com resultado", n=count, total=len(evaluator.names)), False

    # Biblioteca

    def update_library(self, function, own):
        saved = next((f for f in self.library if function and f.name == function.name), None)
        named = own and not self.name_problem(self.row)
        self.shareButton.setVisible(own)
        self.shareButton.setEnabled(named and saved != function)
        self.takeButton.setVisible(function is not None and (not own or saved not in (None, function)))
        self.takeButton.setText(tr("Usar a da biblioteca") if own else tr("Usar neste projeto"))
        self.libraryLabel.setText("" if function is None else
                                  tr("Função da biblioteca. Para mudar, use neste projeto.") if not own else
                                  tr("Só neste projeto.") if saved is None else
                                  tr("Igual à da biblioteca.") if saved == function else
                                  tr("A da biblioteca é diferente. Aqui vale a do projeto."))

    def _change_library(self, change):
        try:
            change()
        except OSError as error:
            QMessageBox.warning(self, tr("Biblioteca"), tr("Não foi possível mudar a biblioteca:\n{error}", error=error))
            return False
        finally:
            self.library = function_library.load()
        return True

    def save_to_library(self):
        """Leva junto as funções que ela usa e que a biblioteca não tem."""
        function, _ = self.current()
        others = with_dependencies(function.name, [f for f in self.library if f.name != function.name], self.project)

        def save():
            for each in others:
                function_library.save(each)
        self._change_library(save)
        self.fill_list()
        self.select(function.name)

    def take_from_library(self):
        function, own = self.current()
        if own:
            self.project[self.row] = next(f for f in self.library if f.name == function.name)
        else:
            measures = {m.name for m in self.measures}
            found = with_dependencies(function.name, self.project, self.library)
            clash = [f.name for f in found if f.name in measures]
            if clash:
                self.statusLabel.setText(tr("Já existe uma medida chamada {name}.", name=clash[0]))
                return
            self.project += found
        self.fill_list()
        self.fill_reference()
        self.select(function.name)

    # Lista da direita

    def fill_reference(self):
        self._named = {i: f.name for i, f in enumerate(self.project)}
        expanded = {self.reference.topLevelItem(i).text(0) for i in range(self.reference.topLevelItemCount())
                    if self.reference.topLevelItem(i).isExpanded()}
        first = not self.reference.topLevelItemCount()
        self.reference.clear()
        groups = [(tr("Medidas"), [(m.name, m.description or tr("Medida em {unit}", unit=m.unit) if m.unit else
                                    m.description or tr("Medida sem unidade")) for m in self.measures]),
                  (tr("Suas funções"), [(f"{f.name}({'; ' * (len(f.arguments) - 1)})" if f.arguments else f.name,
                                         f.description or f.text) for f in self.project])]
        groups += [(tr(title), [(text, tr(description)) for text, description in items]) for title, items in REFERENCE]
        for title, items in groups:
            top = QTreeWidgetItem([title])
            self.reference.addTopLevelItem(top)
            for text, description in items:
                item = QTreeWidgetItem([text])
                item.setData(0, Qt.UserRole, text)
                item.setToolTip(0, description)
                top.addChild(item)
            top.setExpanded(title in expanded or first)

    def insert(self, text):
        if not text or self.row is None:
            return
        cursor = self.textEdit.textCursor()
        cursor.insertText(text)
        inside = text.find('(') + 1
        if inside:      # Deixa o cursor no primeiro valor
            inside += text[inside:inside + 1] == '"'
            cursor.movePosition(cursor.MoveOperation.Left, n=len(text) - inside)
            self.textEdit.setTextCursor(cursor)
        self.textEdit.setFocus()

    # Fim

    def changed(self):
        return (self.project, self.measures, self.height_function) != (
            self.area.functions, self.area.measures, self.area.height_function)

    def accept(self):
        self.finish_name()
        super().accept()

    def reject(self):
        if self.changed() and QMessageBox.question(
                self, tr("Funções"), tr("Descartar as mudanças nas funções?"), QMessageBox.Discard | QMessageBox.Cancel,
                QMessageBox.Cancel) != QMessageBox.Discard:
            return
        super().reject()
