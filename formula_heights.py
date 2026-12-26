"""
Alturas calculadas por uma fórmula, dentro da área Imagens.

Cada foto guarda medidas com nome (d1, d2...), digitadas ou feitas sobre ela, e a fórmula escolhida
transforma essas medidas em altura. As contas ficam em height_formulas.py.
"""
import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QComboBox, QDialog, QLineEdit, QVBoxLayout, QWidget

import height_formulas
import theme
from formatting import number, parse_height, significant
from formula_dialog import FormulaDialog
from height_formulas import REMAINING, REMOVED, VICKERS, Formula, FormulaError
from i18n import tr
from photo_view import MEASURE, SELECT
from scale import METERS

# Grupos de medidas de uma foto. 'new' são as da indentação nova, na foto em que houve a troca
VALUES, NEW = 'values', 'new'


class FormulaHeightsMixin:
    def init_formulas(self):
        self.formula = None         # A que calcula as alturas, ou None se elas são digitadas
        self.formulas = []          # As criadas pelo usuário, salvas no projeto
        # {foto: {'values': {medida: valor}, 'new': {...}, 'switched': bool}}, em que o valor é
        # {'text': digitado} ou {'line': [x0, y0, x1, y1] em px da foto original}
        self.photo_values = {}
        self.target = None          # (grupo, medida) que a próxima linha na foto vai preencher
        self.measuring = False      # Medindo em série: continua na próxima foto

    # Construção da tela

    def build_formula_choice(self, section):
        self.formulaCombo = QComboBox()
        self.formulaCombo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.formulaCombo.setMinimumContentsLength(8)
        self.formulaCombo.setToolTip(tr("Alturas digitadas uma a uma, ou calculadas das medidas de cada foto."))
        self.formulaCombo.activated.connect(lambda _: self.set_formula(self.formulaCombo.currentData()))
        self.formulaButton = self._button(tr("Fórmulas…"), self.open_formula_dialog,
                                          tr("Cria e edita as contas que transformam medidas em altura."))
        self._row(section, tr("Origem"), self.formulaCombo, self.formulaButton)
        self.formulaNote = self._note(section)
        self.fill_formula_choice()

    def build_values_section(self, column):
        self.valuesSection = QWidget()
        outer = QVBoxLayout(self.valuesSection)
        outer.setContentsMargins(0, 0, 0, 0)
        section = self._section(outer, tr("Medidas para a altura"))
        self.valuesNote = self._note(section)
        self.valueFields = {}       # {(grupo, medida): campo}
        self.valueButtons = {}
        self.valueRows = {}
        for group in (VALUES, NEW):
            if group == NEW:
                self.switchCheck = QCheckBox(tr("Troca de indentação nesta foto"))
                self.switchCheck.setToolTip(tr(
                    "Marque quando a indentação está sumindo e você fez outra nesta mesma superfície.\n"
                    "Meça as duas nesta foto: a antiga dá a altura dela, e a nova vale para as próximas."))
                self.switchCheck.clicked.connect(self.switch_reference)
                section.addWidget(self.switchCheck)
            box = QWidget()
            rows = QVBoxLayout(box)
            rows.setContentsMargins(0, 0, 0, 0)
            rows.setSpacing(theme.px(7))
            section.addWidget(box)
            self.valueRows[group] = box
        column.addWidget(self.valuesSection)
        self.rebuild_value_rows()

    def rebuild_value_rows(self):
        """Uma linha por medida da fórmula, em cada grupo."""
        self.valueFields, self.valueButtons = {}, {}
        for group, box in self.valueRows.items():
            rows = box.layout()
            while rows.count():
                old = rows.takeAt(0).widget()
                old.hide()
                old.deleteLater()
            for variable in self.formula.variables if self.formula else ():
                key = (group, variable)
                row = QWidget()
                line = QVBoxLayout(row)
                line.setContentsMargins(0, 0, 0, 0)
                field = QLineEdit()
                field.setAlignment(Qt.AlignRight)
                field.setPlaceholderText(tr("sem valor"))
                field.editingFinished.connect(self.store_values)
                field.returnPressed.connect(lambda key=key: self.next_value(key))
                button = self._button(tr("Medir"), lambda key=key: self.toggle_measuring(key),
                                      tr("Arraste sobre a foto. As medidas que faltam são pedidas em seguida."))
                button.setCheckable(True)
                self._row(line, tr("{name} (nova)", name=variable) if group == NEW else variable, field, button)
                rows.addWidget(row)
                self.valueFields[key], self.valueButtons[key] = field, button

    # Fórmula em uso

    def fill_formula_choice(self):
        self.formulaCombo.clear()
        self.formulaCombo.addItem(tr("Digitadas"), None)
        for formula in [VICKERS, *self.formulas]:
            self.formulaCombo.addItem(tr(formula.name) if formula.key else formula.name, formula)

    def update_formula_choice(self):
        choices = [None, VICKERS, *self.formulas]
        self.formulaCombo.setCurrentIndex(choices.index(self.formula))
        self.formulaNote.setVisible(self.formula is not None)
        if self.formula:
            self.formulaNote.setText(f"{tr(height_formulas.KINDS[self.formula.kind])} = {self.formula.text}")

    def set_formula(self, formula):
        """formula None: as alturas passam a ser as digitadas."""
        if formula == self.formula:
            return
        self.store_height()
        if formula is None and not any(self.heights.get(name) for name in self.names()):
            # Quem quer ajustar as alturas calculadas parte delas, e não de campos vazios
            self.heights.update({name: number(value, 6) for name, value in zip(self.names(), self.height_values())
                                 if value is not None})
        self.stop_measuring_values()
        self.formula = formula
        self.rebuild_value_rows()
        self.on_heights_changed()

    def open_formula_dialog(self):
        self.store_height()
        dialog = FormulaDialog(self.formulas, self.formula, self.unitCombo.currentData(), self)
        if dialog.exec() == QDialog.Accepted:
            self.formulas, formula = dialog.result_formulas()
            self.fill_formula_choice()
            self.set_formula(formula)
            self.update_formula_choice()

    # Medidas de cada foto

    def photo_entry(self, name):
        return self.photo_values.get(name) or {VALUES: {}, NEW: {}, 'switched': False}

    def set_value(self, name, key, value):
        """value None apaga a medida."""
        group, variable = key
        entry = self.photo_values.setdefault(name, self.photo_entry(name))
        if value is None:
            entry[group].pop(variable, None)
        else:
            entry[group][variable] = value

    def value_number(self, name, value):
        """Medida na unidade das alturas. FormulaError se falta a escala ou a unidade."""
        if 'text' in value:
            return parse_height(value['text'])
        x, y, unit = self.pixel
        height_unit = self.unitCombo.currentData()
        if unit not in METERS:
            raise FormulaError(tr("Defina a escala da foto: há medidas feitas sobre ela."))
        if height_unit not in METERS:
            raise FormulaError(tr("Escolha a unidade das alturas, em Todas as imagens."))
        x0, y0, x1, y1 = value['line']
        delta = self.frame(name) @ (x1 - x0, y1 - y0, 0)
        return float(np.hypot(delta[0] * x, delta[1] * y)) * METERS[unit] / METERS[height_unit]

    def formula_result(self, name, group):
        """(resultado, aviso) da fórmula com as medidas de um grupo. O resultado é None se não dá para calcular."""
        found = self.photo_entry(name)[group]
        missing = [variable for variable in self.formula.variables if variable not in found]
        if missing:
            text = tr("Falta medir na indentação nova: {names}") if group == NEW else tr("Falta medir: {names}")
            return None, text.format(names=", ".join(missing))
        try:
            values = {variable: self.value_number(name, found[variable]) for variable in self.formula.variables}
            result = self.formula.expression(values)
        except FormulaError as error:
            return None, str(error)
        if result <= 0 and self.formula.kind in (REMAINING, REMOVED):
            return result, tr("O resultado da fórmula não é positivo. Confira as medidas.")
        if height_formulas.diagonals_differ(self.formula, values):
            return result, tr("As diagonais diferem mais de 5%. Confira as medidas.")
        return result, None

    def compute_formula(self):
        """(alturas, avisos), um de cada por foto."""
        results, references, warnings = [], {}, []
        for i, name in enumerate(self.names()):
            result, warning = self.formula_result(name, VALUES)
            if i == 0 and self.formula.kind == REMOVED:
                warning = None      # A primeira foto é o zero: não há anterior para comparar
            if self.formula.kind == REMAINING and self.photo_entry(name)['switched']:
                references[i], other = self.formula_result(name, NEW)
                warning = "\n".join(filter(None, (warning, other))) or None
            results.append(result)
            warnings.append(warning)
        found = height_formulas.heights(self.formula.kind, results, references)
        for i, (result, height) in enumerate(zip(results, found)):
            if height is None and result is not None:
                warnings[i] = "\n".join(filter(None, (
                    warnings[i], tr("Sem altura: falta uma medida em uma foto anterior, que liga esta às outras."))))
        if self.formula.kind == REMAINING:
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

    def formula_height_values(self):
        return self.compute_formula()[0]

    def add_formula_warnings(self, warnings, values):
        """Junta aos avisos de altura de cada foto os das medidas, quando há uma fórmula."""
        if not self.formula or not any(self.photo_values.get(name) for name in self.names()):
            return warnings
        unusual = height_formulas.unusual_steps(values)
        for i, own in enumerate(self.compute_formula()[1]):
            step = tr("A distância até a anterior é muito maior que as outras. Confira.") if i in unusual else None
            warnings[i] = "\n".join(filter(None, (own, warnings[i], step))) or None
        return warnings

    # Campos

    def value_text(self, name, key):
        value = self.photo_entry(name)[key[0]].get(key[1])
        if value is None:
            return ""
        if 'text' in value:
            return value['text']
        try:
            return significant(self.value_number(name, value))
        except FormulaError:
            return tr("medida na foto")

    def update_values_section(self):
        name = self.current_name()
        self.heightEdit.setReadOnly(self.formula is not None)
        self.heightEdit.setToolTip(tr("Calculada das medidas abaixo.") if self.formula else
                                   tr("Enter grava e passa para a próxima imagem."))
        self.valuesSection.setVisible(self.formula is not None and name is not None)
        if not self.formula or name is None:
            return
        entry = self.photo_entry(name)
        # A troca só existe quando o resultado é relativo a uma marca que vai sumindo
        self.switchCheck.setVisible(self.formula.kind == REMAINING)
        self.switchCheck.setChecked(entry['switched'])
        self.valueRows[NEW].setVisible(self.formula.kind == REMAINING and entry['switched'])
        first = self.formula.kind == REMOVED and self.layer_panel.row() == 0
        unit = self.unitCombo.currentData()
        self.valuesNote.setText(
            tr("Esta é a primeira foto, com altura 0. As medidas começam na segunda.") if first else
            tr("Valores em {unit}.", unit=unit) if unit else tr("Valores na unidade das alturas, ainda não definida."))
        for key, field in self.valueFields.items():
            text = self.value_text(name, key)
            field.setProperty('name', name)
            field.setProperty('shown', text)
            field.setEnabled(not first)
            self.valueButtons[key].setEnabled(not first)
            self.valueButtons[key].setChecked(key == self.target)
            if field.text() != text:
                field.setText(text)

    def store_values(self):
        """Grava os campos editados. Cada campo pertence à foto em sua propriedade name."""
        changed, valid = False, True
        for key, field in self.valueFields.items():
            name, text = field.property('name'), field.text().strip()
            # Comparar com o texto mostrado evita trocar uma medida feita na foto pelo seu valor arredondado
            if not name or text == field.property('shown'):
                continue
            try:
                parse_height(text)
            except ValueError:
                self.message.emit(tr("“{text}” não é um número. A medida não foi alterada.", text=text))
                field.setText(field.property('shown'))
                valid = False
                continue
            self.set_value(name, key, {'text': text} if text else None)
            field.setProperty('shown', text)
            changed = True
        if changed:
            self.on_heights_changed()
        return valid

    def visible_keys(self):
        """Medidas pedidas na foto atual, na ordem da tela."""
        entry = self.photo_entry(self.current_name())
        return [key for key in self.valueFields
                if key[0] == VALUES or (self.formula.kind == REMAINING and entry['switched'])]

    def next_value(self, key):
        """Enter: grava e vai para o próximo campo, ou para a próxima foto depois do último."""
        if not self.store_values():
            return
        keys = self.visible_keys()
        position = keys.index(key) + 1
        if position == len(keys):
            if self.layer_panel.row() + 1 == self.imageList.count():
                return
            self.imageList.setCurrentRow(self.layer_panel.row() + 1)
            position = 0
        field = self.valueFields[keys[position]]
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
        self.target, self.measuring = key, True
        self.update_values_section()

    def stop_measuring_values(self):
        """Escolher uma ferramenta encerra a série."""
        self.target, self.measuring = None, False
        for button in self.valueButtons.values():
            button.setChecked(False)

    def missing_key(self):
        entry = self.photo_entry(self.current_name())
        return next((key for key in self.visible_keys() if key[1] not in entry[key[0]]), None)

    def continue_measuring_values(self):
        """Pede a próxima medida que falta nesta foto, ou espera a próxima foto."""
        if not self.measuring or not self.formula or self.current_name() is None:
            return
        key = self.missing_key()
        if key and self.valueFields[key].isEnabled():
            self.start_measuring_value(key)
        else:
            self.set_tool(SELECT)
            self.measuring = True

    def store_measured_value(self, line):
        name, unit = self.current_name(), self.pixel[2]
        typed = any('text' in value for photo in self.names() for group in (VALUES, NEW)
                    for value in self.photo_entry(photo)[group].values())
        if unit in METERS and not self.unitCombo.currentData() and not typed:
            # Sem nada digitado, a unidade da foto serve. Com algo digitado, só o usuário sabe qual é
            self.unitCombo.blockSignals(True)
            self.unitCombo.setCurrentIndex(self.unitCombo.findData(unit))
            self.unitCombo.blockSignals(False)
        self.set_value(name, self.target, {'line': line})
        self.on_heights_changed()
        self.continue_measuring_values()

    def value_lines(self):
        """[(ponto, ponto, texto)] das medidas com nome feitas sobre a foto mostrada."""
        name = self.current_name()
        if not self.formula or name is None:
            return []
        found = []
        for group, variable in self.visible_keys():
            value = self.photo_entry(name)[group].get(variable)
            if value and 'line' in value:
                (a, b), = self.lines_on_photo([value['line']])
                label = tr("{name} (nova)", name=variable) if group == NEW else variable
                found.append((a, b, f"{label}: {self.format_line(a, b)}"))
        return found

    # Arquivos

    def with_formula_columns(self, rows):
        """(linhas, cabeçalho) do CSV de alturas, com as medidas depois da altura."""
        header = ["Arquivo", "Valor"]
        if not self.formula:
            return rows, header
        keys = [key for key in self.valueFields if key[0] == VALUES or self.formula.kind == REMAINING]
        header += [f"{variable} (nova)" if group == NEW else variable for group, variable in keys]
        extended = []
        for name, height in rows:
            entry, columns = self.photo_entry(name), []
            for group, variable in keys:
                value = entry[group].get(variable) if group == VALUES or entry['switched'] else None
                try:
                    columns.append("" if value is None else self.value_number(name, value))
                except FormulaError:
                    columns.append("")
            extended.append((name, height, *columns))
        return extended, header

    def get_formula_state(self):
        return {
            'used': None if self.formula is None else self.formula.key or self.formula.name,
            'builtin': bool(self.formula and self.formula.key),
            'saved': [{'name': f.name, 'text': f.text, 'kind': f.kind} for f in self.formulas],
            'photos': {name: {VALUES: dict(entry[VALUES]), NEW: dict(entry[NEW]), 'switched': entry['switched']}
                       for name, entry in self.photo_values.items()},
        }

    def set_formula_state(self, state):
        """state None: projeto de antes das fórmulas."""
        state = state or {'used': None, 'builtin': False, 'saved': [], 'photos': {}}
        self.stop_measuring_values()
        self.formulas = [Formula(f['name'], f['text'], f['kind']) for f in state['saved']]
        self.photo_values = {name: {VALUES: dict(entry[VALUES]), NEW: dict(entry[NEW]), 'switched': entry['switched']}
                             for name, entry in state['photos'].items()}
        self.formula = VICKERS if state['builtin'] else next(
            (f for f in self.formulas if f.name == state['used']), None)
        self.fill_formula_choice()
        self.rebuild_value_rows()
