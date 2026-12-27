"""
Aba Valores: resultados de funções com um nome, para conferir sem usar a função em outro lugar.

Um valor existe só na foto em que foi criado ou, se é global, em todas. No global, cada foto faz a
conta com as medidas dela. A classe Value está em functions.py, e a lista, em ImagesArea.values.
"""
import html
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QDialog, QHBoxLayout, QLabel, QVBoxLayout, QWidget

import function_library
import theme
from expressions import FormulaError, check_name
from formatting import shown
from functions import OWN, Measure, Registry, explain, references_in, with_dependencies
from i18n import tr
from value_dialog import ValueDialog, tip


class ValuesTabMixin:
    def build_values_page(self, column):
        section = self._section(column, tr("Valores"))
        self.valuesTitle = section.itemAt(0).widget()
        self.valuesHelp = self._note(section)
        self.newValueButton = self._button(tr("Novo valor…"), self.create_value,
                                           tr("Dá um nome ao resultado de uma conta, para conferir aqui."))
        self.valueFunctionsButton = self._button(tr("Funções…"), self.open_function_dialog,
                                                 tr("Cria e edita as contas feitas com as medidas."))
        self._row(section, self.newValueButton, self.valueFunctionsButton, stretch=True)
        self.valueList = QVBoxLayout()
        self.valueList.setSpacing(0)
        column.addLayout(self.valueList)
        self.value_rows = []        # [(Value, resultado, aviso, Global, lixeira)] da foto mostrada

    def photo_values_shown(self, photo):
        """Os valores que a foto mostra: os dela e os globais."""
        return [v for v in self.values if v.photo in (None, photo)]

    def update_values_page(self):
        name = self.current_name()
        self._clear(self.valueList)
        self.value_rows = []
        self.newValueButton.setEnabled(name is not None)
        self.valueFunctionsButton.setEnabled(name is not None)
        if name is None:
            self.valuesTitle.setText(tr("Valores"))
            self.valuesHelp.setText("")
            return
        stem = Path(name).stem
        self.valuesTitle.setText(tr("Valores da imagem {name}", name=stem if len(stem) <= 14 else f"{stem[:6]}…{stem[-6:]}"))
        found = self.photo_values_shown(name)
        self.valuesHelp.setText("" if found else tr(
            "Nenhum ainda. Um valor mostra o resultado de uma conta nesta foto, com o nome que você der."))
        self.valuesHelp.setVisible(not found)
        evaluator, row = self.evaluator(), self.names().index(name)
        for value in found:
            result, error = evaluator.attempt_value(value, row)
            self._value_row(value, result, error)

    def _value_row(self, value, result, error):
        rows = QVBoxLayout()
        frame = QWidget()
        outer = QVBoxLayout(frame)
        outer.setContentsMargins(0, 0, 0, 0)
        section = self._section(outer, value.name if len(value.name) <= 14 else f"{value.name[:13]}…")
        title = section.takeAt(0).widget()
        title.setToolTip(value.name)
        top = QHBoxLayout()
        top.setSpacing(theme.px(8))
        top.addWidget(title)
        top.addStretch()
        shown_result = QLabel(shown(result) if result else tr("vazio"))
        shown_result.setObjectName('title' if result else 'muted')
        shown_result.setTextInteractionFlags(Qt.TextSelectableByMouse)
        trash = self._trash_button(lambda: self.ask_delete_value(value), tr("Apagar o valor {name}", name=value.name))
        top.addWidget(shown_result)
        top.addWidget(trash)
        rows.addLayout(top)
        text = value.text if len(value.text) <= 20 else f"{value.text[:19]}…"
        edit = self._button(text, lambda: self.edit_value(value), self.value_tip(value))
        check = QCheckBox(tr("Global"))
        check.setToolTip(tr("Mostra este valor em todas as fotos. Cada uma calcula o seu, com as medidas dela."))
        check.setChecked(value.photo is None)
        check.clicked.connect(lambda checked: self.set_global(value, checked))
        below = QHBoxLayout()
        below.addWidget(edit)
        below.addStretch()
        below.addWidget(check)
        rows.addLayout(below)
        section.addLayout(rows)
        warning = None
        if error:
            warning = self._note(section, 'warning')
            warning.setText(error)
            entry = self.photo_entry(self.current_name())[OWN]
            missing = next((n for n in self.registry.value_measures(value)
                            if n not in entry and self.registry.measures[n].unit), None)
            if missing:
                section.addWidget(self._button(tr("Medir {name}", name=missing),
                                               lambda: self.start_measuring_value((OWN, missing)),
                                               tr("Arraste sobre a foto. As medidas que faltam são pedidas em seguida.")))
        self.valueList.addWidget(frame)
        self.value_rows.append((value, shown_result, warning, check, trash))

    def value_tip(self, value):
        """A conta inteira e o que é cada função dela."""
        lines = [html.escape(value.text)]
        for name in dict.fromkeys(r.name for r in references_in(value.text) if self.function(r.name)):
            lines.append(tip(*explain(name, self.functions, ())))
        return "<br><br>".join([*lines, tr("Clique para editar.")])

    # Mudanças

    def value_names(self):
        return {v.name for v in self.values}

    def value_clash(self, value, current=None):
        """O motivo de não poder haver um valor assim, ou "". current: o que ele substitui."""
        if value.name in self.taken_names():
            return tr("Já existe uma medida ou função chamada {name}.", name=value.name)
        for other in self.values:
            if other != current and other.name == value.name and (
                    None in (other.photo, value.photo) or other.photo == value.photo):
                return (tr("Já existe um valor global chamado {name}.", name=value.name) if other.photo is None else
                        tr("Já existe um valor chamado {name} na imagem {photo}.", name=value.name,
                           photo=Path(other.photo).stem))
        return ""

    def available_functions(self):
        """As do projeto e, depois, as que só estão na biblioteca."""
        own = {f.name for f in self.functions}
        return [*self.functions, *(f for f in function_library.load() if f.name not in own)]

    def definitions_for(self, value):
        """(funções, medidas) do projeto com o que o valor precisa: funções da biblioteca e medidas novas."""
        functions, library = list(self.functions), function_library.load()
        for reference in references_in(value.text):
            functions += with_dependencies(reference.name, functions, library)
        known, new = {m.name for m in self.measures}, []
        registry = Registry(functions, self.measures)
        wanted = [n for f in functions[len(self.functions):] for n in registry.unknown(f.name)]
        wanted += registry.unknown_in(value.text)
        for name in dict.fromkeys(wanted):
            try:
                check_name(name)
            except FormulaError:
                continue
            if name not in known:
                new.append(Measure(name))
        return functions, [*self.measures, *new]

    def registry_for(self, value):
        return Registry(*self.definitions_for(value), self.height_function)

    def create_value(self):
        self.store_height()
        dialog = ValueDialog(self, parent=self.window())
        if dialog.exec() == QDialog.Accepted:
            self.put_value(dialog.value())

    def edit_value(self, value):
        self.store_height()
        dialog = ValueDialog(self, value, self.window())
        if dialog.exec() == QDialog.Accepted:
            self.put_value(dialog.value(), value)

    def put_value(self, value, old=None):
        """Cria o valor, ou o põe no lugar de old, com as definições que faltam."""
        functions, measures = self.definitions_for(value)
        if old is None:
            self.values = [*self.values, value]
        else:
            self.values = [value if v is old else v for v in self.values]
        if functions != self.functions or measures != self.measures:
            self.change_definitions(functions, measures, self.height_function)
        else:
            self.on_heights_changed()

    def set_global(self, value, checked):
        """Ao deixar de ser global, o valor fica só na foto mostrada."""
        new = replace(value, photo=None if checked else self.current_name())
        problem = self.value_clash(new, value)
        if problem:
            self.message.emit(problem)
            self.update_values_page()
            return
        self.put_value(new, value)

    def ask_delete_value(self, value):
        text = (tr("Apagar o valor {name} de todas as fotos?", name=value.name) if value.photo is None else
                tr("Apagar o valor {name} desta foto?", name=value.name))
        if self._confirm(tr("Apagar valor"), text + "\n\n" + tr("A função e as medidas continuam no projeto.")):
            self.values = [v for v in self.values if v is not value]
            for name in self.registry.value_measures(value):
                self.forget_unused(name)
            self.on_heights_changed()
