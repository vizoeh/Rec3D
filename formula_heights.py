"""
Medidas com nome, funções e alturas calculadas, dentro da área Imagens.

Cada foto guarda valores das medidas (d1, d2...), digitados ou feitos sobre ela. As funções fazem
contas com eles, e uma delas pode dar a altura de cada foto. As contas ficam em functions.py, a lista
de medidas da foto, em measure_list.py, e a aba Valores, em values_tab.py.
"""
from dataclasses import replace

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QDialog, QMessageBox, QVBoxLayout, QWidget

import function_library
import height_formulas
from expressions import FormulaError, rename
from formatting import number, parse_height, shown
from formula_dialog import FunctionDialog
from functions import NEW, OWN, PHOTO, Evaluator, Function, Measure, Registry, Value, with_dependencies
from height_formulas import KIND_NOTES, KINDS, REMAINING, REMOVED, VICKERS_MEASURES, VICKERS_TEXT
from i18n import tr
from measure_dialog import MeasureDialog
from measure_list import MeasureListMixin
from photo_view import MEASURE, SELECT
from scale import METERS
from values_tab import ValuesTabMixin
from values_table import ValuesTable

TYPED, VICKERS, LIBRARY = '', '#vickers', '#library:'       # Escolhas de origem que não são funções do projeto


class FormulaHeightsMixin(MeasureListMixin, ValuesTabMixin):
    def init_formulas(self):
        self.measures = []              # [Measure], na ordem em que aparecem
        self.functions = []             # [Function] do projeto
        self.values = []                # [Value] da aba Valores
        self.height_function = None     # Nome da que calcula as alturas, ou None se elas são digitadas
        self.height_kind = REMAINING    # O que o resultado dela representa
        self.unit_adopted = False       # A unidade das alturas veio da função, e não do usuário
        # {foto: {'values': {medida: valor}, 'new': {...}, 'switched': bool}}, em que o valor é
        # {'text': digitado} ou {'line': [x0, y0, x1, y1] em px da foto original}. 'new' são as da
        # indentação nova, na foto em que houve a troca
        self.photo_values = {}
        self.target = None              # (grupo, medida) que a próxima linha na foto vai preencher
        self.measuring = False          # Medindo em série: continua na próxima foto
        self.rebuild_registry()

    def rebuild_registry(self):
        self.registry = Registry(self.functions, self.measures, self.height_function)

    def evaluator(self):
        """Resultados com o que há agora. Não guarde: ele não acompanha as mudanças."""
        return Evaluator(self.registry, self)

    def function(self, name):
        return next((f for f in self.functions if f.name == name), None)

    # Valores que o Evaluator pede, além de names() e pixel

    def photo_entry(self, name):
        return self.photo_values.get(name) or {OWN: {}, NEW: {}, 'switched': False}

    def measure(self, measure, photo, group):
        """(número, unidade) da medida, ou None se ela não foi feita. FormulaError se falta a escala."""
        value, unit = self.photo_entry(photo)[group].get(measure.name), measure.unit
        if value is None:
            return None
        if 'text' in value:
            return parse_height(value['text']), unit
        if not unit:
            raise FormulaError(tr("Escolha a unidade da medida {name}: ela foi feita sobre a foto.", name=measure.name))
        if unit == 'px':
            return self.line_length(photo, value['line']), unit
        x, y, own = self.pixel
        if own not in METERS:
            raise FormulaError(tr("Defina a escala da foto: há medidas feitas sobre ela."))
        return self.line_length(photo, value['line'], x, y) * METERS[own] / METERS[unit], unit

    def measure_pixels(self, name, photo, group):
        """Comprimento em px da foto atual, ou None se a medida não foi feita sobre a foto."""
        value = self.photo_entry(photo)[group].get(name)
        return self.line_length(photo, value['line']) if value and 'line' in value else None

    def line_length(self, photo, line, x=1.0, y=1.0):
        x0, y0, x1, y1 = line
        delta = self.frame(photo) @ (x1 - x0, y1 - y0, 0)
        return float(np.hypot(delta[0] * x, delta[1] * y))

    def height_unit(self):
        return self.unitCombo.currentData()

    def heights_for(self, evaluator):
        if evaluator.registry.height_function:
            return self.heights_from(evaluator)[0]
        return [parse_height(self.heights.get(name, "")) for name in evaluator.names]

    def heights_from(self, evaluator):
        """(alturas, avisos), um de cada por foto, pela função do evaluator."""
        name, unit = evaluator.registry.height_function, self.height_unit()
        function = evaluator.registry.functions[name]
        results, references, warnings = [], {}, []

        def result(i, group):
            evaluator.fresh()
            value, warning = evaluator.attempt(name, i, group)
            if value and value[1]:
                if value[1] in METERS and unit:
                    value = value[0] * METERS[value[1]] / METERS[unit], unit
                elif value[1] in METERS:
                    return None, tr("Escolha a unidade das alturas, em Todas as imagens.")
                elif unit:
                    return None, tr("O resultado está em {a}, e as alturas, em {b}. Mude a unidade da medida ou da função.",
                                    a=value[1], b=unit)
            if value is None:
                return None, warning
            if value[0] <= 0 and self.height_kind in (REMAINING, REMOVED):
                return value[0], tr("O resultado da função não é positivo. Confira as medidas.")
            if height_formulas.is_vickers(function):
                diagonals = [evaluator.attempt(d, i, group)[0] for d in VICKERS_MEASURES]
                if all(diagonals) and height_formulas.diagonals_differ(*(d[0] for d in diagonals)):
                    return value[0], tr("As diagonais diferem mais de 5%. Confira as medidas.")
            return value[0], None

        for i, photo in enumerate(evaluator.names):
            value, warning = result(i, OWN)
            if i == 0 and self.height_kind == REMOVED:
                warning = None      # A primeira foto é o zero: não há anterior para comparar
            if self.height_kind == REMAINING and self.photo_entry(photo)['switched']:
                references[i], other = result(i, NEW)
                warning = "\n".join(filter(None, (warning, other))) or None
            results.append(value)
            warnings.append(warning)
        found = height_formulas.heights(self.height_kind, results, references)
        for i, (value, height) in enumerate(zip(results, found)):
            if height is None and value is not None:
                warnings[i] = "\n".join(filter(None, (
                    warnings[i], tr("Sem altura: falta uma medida em uma foto anterior, que liga esta às outras."))))
        if self.height_kind == REMAINING:
            self.warn_deleted_switches(warnings)
        return found, warnings

    def warn_deleted_switches(self, warnings):
        """Sem a foto da troca, as seguintes seriam comparadas com a indentação errada."""
        names = self.names()
        for deleted in sorted(set(self.photo_values) - set(names)):
            after = [i for i, name in enumerate(names) if name > deleted]
            if self.photo_values[deleted]['switched'] and after:
                text = tr("A imagem {name}, apagada, tinha uma troca de indentação. Daqui em diante as alturas podem ter "
                          "um salto. Voltar às originais traz a imagem de volta.", name=deleted)
                warnings[after[0]] = "\n".join(filter(None, (warnings[after[0]], text)))

    def add_formula_warnings(self, warnings, values):
        """Junta aos avisos de altura de cada foto os das medidas, quando há uma função."""
        if not self.height_function or not any(self.photo_values.get(name) for name in self.names()):
            return warnings
        unusual = height_formulas.unusual_steps(values)
        for i, own in enumerate(self.heights_from(self.evaluator())[1]):
            step = tr("A distância até a anterior é muito maior que as outras. Confira.") if i in unusual else None
            warnings[i] = "\n".join(filter(None, (own, warnings[i], step))) or None
        return warnings

    # Construção da tela

    def build_formula_choice(self, section):
        self.formulaCombo = QComboBox()
        self.formulaCombo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.formulaCombo.setMinimumContentsLength(8)
        self.formulaCombo.setToolTip(tr("Alturas digitadas uma a uma, ou o resultado de uma função em cada foto."))
        self.formulaCombo.activated.connect(lambda _: self.choose_height(self.formulaCombo.currentData()))
        self.formulaButton = self._button(tr("Funções…"), self.open_function_dialog,
                                          tr("Cria e edita as contas feitas com as medidas."))
        self._row(section, tr("Origem"), self.formulaCombo, self.formulaButton)
        self.formulaNote = self._note(section)
        self.kindBox = QWidget()
        rows = QVBoxLayout(self.kindBox)
        rows.setContentsMargins(0, 0, 0, 0)
        self.kindCombo = QComboBox()
        self.kindCombo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.kindCombo.setMinimumContentsLength(10)
        for i, (kind, text) in enumerate(KINDS.items()):
            self.kindCombo.addItem(tr(text), kind)
            self.kindCombo.setItemData(i, tr(KIND_NOTES[kind]), Qt.ToolTipRole)
        self.kindCombo.activated.connect(lambda _: self.set_height_kind(self.kindCombo.currentData()))
        self._row(rows, tr("O resultado é"), self.kindCombo)
        section.addWidget(self.kindBox)
        self.tableButton = self._button(tr("Tabela de medidas e funções…"), self.open_values_table,
                                        tr("Todas as medidas e resultados, uma linha por foto. Também exporta em CSV."))
        section.addWidget(self.tableButton)
        self.fill_formula_choice()

    # Funções e medidas do projeto

    def change_definitions(self, functions, measures, height_function):
        """Troca as funções e as medidas do projeto e refaz o que depende delas."""
        self.stop_measuring_values()
        self.functions, self.measures, self.height_function = list(functions), list(measures), height_function
        self.rebuild_registry()
        self.shown_rows = {}        # A descrição das medidas também pode ter mudado
        self.fill_formula_choice()
        self.on_heights_changed()

    def fill_formula_choice(self):
        """Origens possíveis das alturas: digitar, funções do projeto, da biblioteca e o modelo Vickers."""
        combo, own = self.formulaCombo, {f.name for f in self.functions}
        combo.clear()
        combo.addItem(tr("Digitadas"), TYPED)
        for function in self.functions:
            if function.type == PHOTO and not function.arguments:
                combo.addItem(function.name, function.name)
                combo.setItemData(combo.count() - 1, function.description or None, Qt.ToolTipRole)
        if not any(height_formulas.is_vickers(f) for f in self.functions):
            combo.addItem(tr("Vickers (modelo)"), VICKERS)
        for function in function_library.load():
            if function.type == PHOTO and not function.arguments and function.name not in own:
                combo.addItem(tr("{name} (biblioteca)", name=function.name), LIBRARY + function.name)
                combo.setItemData(combo.count() - 1, function.description or None, Qt.ToolTipRole)

    def update_formula_choice(self):
        self.formulaCombo.setCurrentIndex(max(0, self.formulaCombo.findData(self.height_function or TYPED)))
        self.kindCombo.setCurrentIndex(self.kindCombo.findData(self.height_kind))
        self.kindBox.setVisible(self.height_function is not None)
        self.formulaNote.setVisible(self.height_function is not None)
        if self.height_function:
            function = self.function(self.height_function)
            lines = [line for line in function.text.splitlines() if line.strip() and not line.strip().startswith('#')]
            text = lines[-1].strip() if lines else ""
            self.formulaNote.setText(self.registry.errors.get(function.name) or
                                     (text if text.startswith(f"{function.name} =") else f"{function.name} = {text}"))

    def choose_height(self, choice):
        """choice: um dado de formulaCombo."""
        if choice == VICKERS:
            self.use_vickers()
        elif choice.startswith(LIBRARY):
            self.use_library_function(choice[len(LIBRARY):])
        else:
            self.set_height_function(choice or None)
        self.update_formula_choice()

    def use_vickers(self):
        """Cria a função do modelo, que depois pode ser mudada como qualquer outra."""
        taken = [name for name in VICKERS_MEASURES if self.function(name)]
        if taken:
            self.message.emit(tr("O modelo usa a medida {name}, mas já existe uma função com esse nome.", name=taken[0]))
            return
        name = height_formulas.free_name("prof", {f.name for f in self.functions} | {m.name for m in self.measures})
        function = Function(name, VICKERS_TEXT, description=tr("Profundidade da indentação Vickers: diagonal média / 7"))
        self.add_functions([function], VICKERS_MEASURES)
        self.height_kind = REMAINING
        self.set_height_function(name)

    def use_library_function(self, name):
        """Copia a função e as que ela usa para o projeto, e cria as medidas que faltam."""
        found = with_dependencies(name, self.functions, function_library.load())
        if any(f.name == name for f in found):
            registry = Registry([*self.functions, *found], self.measures)
            self.add_functions(found, [n for f in found for n in registry.unknown(f.name)])
            self.set_height_function(name)

    def add_functions(self, functions, measures):
        """measures: nomes de que as funções precisam. Os que já existem ficam como estão."""
        known = {m.name for m in self.measures}
        new = [name for name in dict.fromkeys(measures) if name not in known]
        self.change_definitions([*self.functions, *functions], [*self.measures, *map(Measure, new)], self.height_function)
        if new:
            self.message.emit(tr("Medidas criadas: {names}", names=", ".join(new)))

    def set_height_function(self, name):
        """name None: as alturas passam a ser as digitadas."""
        if name == self.height_function:
            return
        if name:
            error = Registry(self.functions, self.measures, name).errors.get(name)
            if error and not self.registry.errors.get(name):    # Só dá erro por definir a altura
                self.message.emit(error)
                return
        self.store_height()
        if name is None:
            if not any(self.heights.get(photo) for photo in self.names()):
                # Quem quer ajustar as alturas calculadas parte delas, e não de campos vazios
                self.heights.update({photo: number(value, 6) for photo, value in zip(self.names(), self.height_values())
                                     if value is not None})
            elif self.unit_adopted:     # A unidade da função não diz nada sobre o que tinha sido digitado
                self.set_height_unit("")
            self.unit_adopted = False
        self.change_definitions(self.functions, self.measures, name)

    def set_height_kind(self, kind):
        self.store_height()
        self.height_kind = kind
        self.on_heights_changed()

    def set_height_unit(self, unit):
        self.unitCombo.blockSignals(True)
        self.unitCombo.setCurrentIndex(self.unitCombo.findData(unit))
        self.unitCombo.blockSignals(False)

    def adopt_unit(self):
        """Com a unidade das alturas por definir, vale a do resultado da função."""
        if not self.height_function or self.height_unit():
            return
        evaluator = self.evaluator()
        for i in range(len(evaluator.names)):
            evaluator.fresh()
            value, _ = evaluator.attempt(self.height_function, i)
            if value and value[1] in METERS:
                self.set_height_unit(value[1])
                self.unit_adopted = True
                return

    def open_function_dialog(self):
        self.store_height()
        dialog = FunctionDialog(self, self.window())
        if dialog.exec() == QDialog.Accepted:
            if dialog.height_function is None:
                self.set_height_function(None)      # Antes de a função sair, para as alturas virarem digitadas
            for old, new in dialog.renamed:
                self.values = [v.renamed(old, new) for v in self.values]
            self.change_definitions(dialog.project, dialog.measures, dialog.height_function)

    def open_values_table(self):
        self.store_height()
        ValuesTable(self, self.window()).exec()

    # Definição das medidas

    def taken_names(self):
        return {m.name for m in self.measures} | {f.name for f in self.functions}

    def edit_measure(self, name):
        self.store_values()
        current = self.registry.measures[name]
        dialog = MeasureDialog(self.taken_names() - {name}, current, self.window())
        if dialog.exec() != QDialog.Accepted:
            return
        if dialog.deleted:
            self.delete_measure(name)
        else:
            self.change_measure(name, dialog.measure())

    def change_measure(self, name, new):
        """Troca a definição. As funções e os valores acompanham o nome."""
        for entry in self.photo_values.values():
            for group in (OWN, NEW):
                if name in entry[group]:
                    entry[group] = {new.name if n == name else n: value for n, value in entry[group].items()}
        functions = [replace(f, text=rename(f.text, f.arguments, name, new.name)) for f in self.functions]
        self.values = [v.renamed(name, new.name) for v in self.values]
        self.change_definitions(functions, [new if m.name == name else m for m in self.measures], self.height_function)

    def delete_measure(self, name):
        users = [f.name for f in self.functions if any(r.name == name for r in self.registry.references(f.name))]
        users += [v.name for v in self.values if name in self.registry.value_measures(v)]
        count = sum(name in entry[OWN] or name in entry[NEW] for entry in self.photo_values.values())
        if users or count:
            text = tr("Apagar a medida {name} e os valores dela em {n} fotos?", name=name, n=count)
            if users:
                text += "\n\n" + tr("Estas funções e valores usam a medida e vão parar de funcionar: {names}", names=", ".join(users))
            if QMessageBox.question(self, tr("Apagar medida"), text, QMessageBox.Yes | QMessageBox.Cancel,
                                    QMessageBox.Cancel) != QMessageBox.Yes:
                return
        for entry in self.photo_values.values():
            entry[OWN].pop(name, None)
            entry[NEW].pop(name, None)
        self.change_definitions(self.functions, [m for m in self.measures if m.name != name], self.height_function)

    # Campos da foto

    def set_value(self, name, key, value):
        """value None apaga a medida."""
        group, variable = key
        entry = self.photo_values.setdefault(name, self.photo_entry(name))
        if value is None:
            entry[group].pop(variable, None)
        else:
            entry[group][variable] = value

    def height_measures(self):
        """Medidas que a função da altura usa da própria foto."""
        names = self.registry.own_measures(self.height_function) if self.height_function else []
        return [self.registry.measures[name] for name in names]

    def update_values_section(self):
        name = self.current_name()
        self.heightEdit.setReadOnly(self.height_function is not None)
        self.heightEdit.setToolTip(
            tr("Calculada pela função {name}.", name=self.height_function) if self.height_function else
            tr("Enter grava e passa para a próxima imagem."))
        self.update_values_page()
        if name is None:
            self.update_measure_rows()
            self.switchCheck.hide()
            self.valuesNote.setText(tr("Nenhuma medida. Use Medir e arraste sobre a foto."))
            self.valuesNote.show()
        else:
            self.update_measure_section(name)

    def needed_keys(self):
        """Medidas de que esta foto precisa, para a altura e para os valores dela."""
        used = {m.name for m in self.height_measures()}
        for value in self.photo_values_shown(self.current_name()):
            used.update(self.registry.value_measures(value))
        keys = [(OWN, m.name) for m in self.measures if m.name in used]
        if self.height_function and self.height_kind == REMAINING and self.photo_entry(self.current_name())['switched']:
            keys += [(NEW, m.name) for m in self.height_measures()]
        return keys

    def next_value(self, key):
        """Enter: grava e vai para o próximo campo, ou para a próxima foto depois do último."""
        if not self.store_values():
            return
        keys = [k for k in self.needed_keys() if k in self.valueFields]
        if key not in keys:     # Uma medida só desta foto
            return
        position = keys.index(key) + 1
        if position == len(keys):
            if self.layer_panel.row() + 1 == self.imageList.count():
                return
            self.imageList.setCurrentRow(self.layer_panel.row() + 1)
            position = 0
        field = self.valueFields.get(keys[position])
        if field:
            field.setFocus()
            field.selectAll()

    def switch_reference(self, checked):
        name = self.current_name()
        self.store_values()
        self.photo_values.setdefault(name, self.photo_entry(name))['switched'] = checked
        if not checked and self.target and self.target[0] == NEW:
            self.set_tool(SELECT)
        self.on_heights_changed()

    # Medir sobre a foto

    def toggle_measuring(self, key):
        if key == self.target:
            self.set_tool(SELECT)
        else:
            self.start_measuring_value(key)

    def start_measuring_value(self, key):
        self.store_values()
        self.set_tool(MEASURE)
        self.target, self.measuring = key, key in self.needed_keys()
        self.update_values_section()

    def stop_measuring_values(self):
        """Escolher uma ferramenta encerra a série."""
        self.target, self.measuring = None, False
        for button in self.valueButtons.values():
            button.setChecked(False)

    def continue_measuring_values(self):
        """Pede a próxima medida que falta nesta foto, ou espera a próxima foto."""
        if not self.measuring or self.current_name() is None:
            return
        entry = self.photo_entry(self.current_name())
        missing = next((key for key in self.needed_keys()
                        if key[1] not in entry[key[0]] and self.registry.measures[key[1]].unit), None)
        if missing:
            self.start_measuring_value(missing)
        else:
            self.set_tool(SELECT)
            self.measuring = True

    def store_measured_value(self, line):
        self.set_value(self.current_name(), self.target, {'line': line})
        self.on_heights_changed()
        if self.measuring:
            self.continue_measuring_values()
        else:
            self.set_tool(SELECT)

    def value_lines(self):
        """[(ponto, ponto, texto)] das medidas com nome feitas sobre a foto mostrada."""
        name = self.current_name()
        if name is None:
            return []
        found, entry = [], self.photo_entry(name)
        for group, variable, value in [(group, *item) for group in (OWN, NEW) for item in entry[group].items()]:
            if 'line' in value and variable in self.registry.measures and (group == OWN or entry['switched']):
                (a, b), = self.lines_on_photo([value['line']])
                label = tr("{name}, nova", name=variable) if group == NEW else variable
                try:
                    text = shown(self.measure(self.registry.measures[variable], name, group))
                except FormulaError:
                    text = self.format_line(a, b)
                found.append((a, b, f"{label}: {text}"))
        return found

    # Tabela e arquivos

    def table_columns(self):
        """[(chave, título)]: medidas, funções e valores globais. A chave é (grupo, medida), o nome da função ou o Value."""
        columns = [((OWN, m.name), f"{m.name} ({m.unit})" if m.unit else m.name) for m in self.measures]
        if self.height_function and any(self.photo_entry(name)['switched'] for name in self.names()):
            columns += [((NEW, m.name), tr("{name}, nova", name=f"{m.name} ({m.unit})" if m.unit else m.name))
                        for m in self.height_measures()]
        columns += [(f.name, f.name) for f in self.functions if f.type == PHOTO and not f.arguments]
        return columns + [(v, v.name) for v in self.values if v.photo is None]

    def table_cell(self, evaluator, row, key):
        """((número, unidade) ou None, motivo ou None)"""
        evaluator.fresh()
        if isinstance(key, str):
            return evaluator.attempt(key, row)
        if isinstance(key, Value):
            return evaluator.attempt_value(key, row)
        group, name = key
        photo = evaluator.names[row]
        if group == NEW and not self.photo_entry(photo)['switched'] or name not in self.photo_entry(photo)[group]:
            return None, None
        return evaluator.attempt(name, row, group)

    def project_results(self):
        """[(função, (número, unidade) ou None, motivo, {all.x: (fotos usadas, total)})] das funções sem foto."""
        evaluator, found = self.evaluator(), []
        for function in self.functions:
            if function.type != PHOTO and not function.arguments:
                try:
                    found.append((function, evaluator.result(function.name), None, dict(evaluator.partial)))
                except FormulaError as error:
                    found.append((function, None, str(error), {}))
        return found

    def csv_table(self):
        """(linhas, cabeçalho) do CSV: a altura vem primeiro, para o arquivo poder ser importado."""
        evaluator, columns = self.evaluator(), self.table_columns()
        rows, units = [], {}
        for i, (photo, height) in enumerate(zip(evaluator.names, self.height_values())):
            row = [photo, "" if height is None else height]
            for key, _ in columns:
                value, _ = self.table_cell(evaluator, i, key)
                row.append("" if value is None else value[0])
                if value:
                    units.setdefault(key, set()).add(value[1])
            rows.append(row)
        header = ["Arquivo", "Valor"]
        for key, title in columns:
            unit = units.get(key, set())
            header.append(f"{title} ({min(unit)})" if not isinstance(key, tuple) and len(unit) == 1 and unit != {""} else title)
        if columns or self.functions:
            for function, value, _, _ in self.project_results():
                # O nome na primeira coluna não é de uma foto: a importação de alturas passa por ele
                rows.append([f"{function.name} ({value[1]})" if value and value[1] else function.name, value[0] if value else ""])
        else:
            rows = [row for row in rows if row[1] != ""]
        return rows, header

    def get_function_state(self):
        return {
            'height': self.height_function, 'kind': self.height_kind,
            'functions': [f.as_dict() for f in self.functions],
            'measures': [dict(vars(m)) for m in self.measures],
            'results': [v.as_dict() for v in self.values],
            'photos': {name: {OWN: dict(entry[OWN]), NEW: dict(entry[NEW]), 'switched': entry['switched']}
                       for name, entry in self.photo_values.items()},
        }

    def set_function_state(self, depth):
        """depth: o estado das alturas de um projeto. Os mais antigos não têm funções, ou têm só fórmulas de altura."""
        state = depth.get('functions')
        if state is None and depth.get('formula'):
            state = height_formulas.upgrade(depth['formula'], depth['height_unit'])
        state = state or {'height': None, 'kind': REMAINING, 'functions': [], 'measures': [], 'photos': {}}
        self.stop_measuring_values()
        self.unit_adopted = False
        self.functions = [Function.from_dict(f) for f in state['functions']]
        self.measures = [Measure.from_dict(m) for m in state['measures']]
        self.values = [Value.from_dict(v) for v in state.get('results', ())]     # Os projetos de antes da aba não têm
        self.height_function = state['height'] if self.function(state['height']) else None
        self.height_kind = state['kind']
        self.photo_values = {name: {OWN: dict(entry[OWN]), NEW: dict(entry[NEW]), 'switched': entry['switched']}
                             for name, entry in state['photos'].items()}
        self.rebuild_registry()
        self.fill_formula_choice()
        self.shown_rows = {}
