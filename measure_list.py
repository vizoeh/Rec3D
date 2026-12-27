"""
Lista das medidas da foto, na aba Imagem: as feitas sobre ela e as digitadas, com nome ou sem.

Uma medida sem nome é só uma linha, em ImagesArea.measurements. Ao ganhar um nome, ela passa para
photo_values e pode ser usada nas funções. O nome é o mesmo em todas as fotos, com a unidade e a
descrição dele, mas a medida só aparece nas fotos em que foi feita. Nas outras, o nome é sugerido.
"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QDialog, QLabel, QLineEdit, QMessageBox, QVBoxLayout, QWidget

import theme
from expressions import FormulaError, check_name
from formatting import parse_height, significant
from functions import NEW, OWN, Measure
from height_formulas import REMAINING, REMOVED
from i18n import tr
from measure_dialog import MeasureDialog, NameEdit
from photo_view import MEASURE
from undo import share_undo


class MeasureListMixin:
    def build_measure_section(self, column):
        section = self._section(column, tr("Medidas desta foto"))
        self.valuesNote = self._note(section)
        self.valueFields = {}       # {(grupo, medida): campo do valor}
        self.valueButtons = {}      # {(grupo, medida): Medir}, das que ainda faltam
        self.nameFields = {}        # {medida, ou posição de uma sem nome: campo do nome}
        self.trashButtons = {}      # {(grupo, medida), ou posição de uma sem nome: lixeira}
        self.unitButtons = {}       # {medida: botão com a unidade}
        self.lineValues = {}        # {posição de uma sem nome: (campo do valor, unidade)}
        self.shown_rows = {}        # {grupo: linhas mostradas}, para refazer só quando mudam
        self.saving = False
        self.valueRows = {}
        self.valueRows[OWN] = self._rows_box(section)
        self.measureButton = self._button(tr("Medir na foto"), lambda: self.set_tool(MEASURE),
                                          tr("Arraste sobre a foto para medir uma distância."))
        self.typeButton = self._button(tr("Digitar medida…"), self.create_measure,
                                       tr("Para um valor que não vem da foto, como o de um micrômetro."))
        self._row(section, self.measureButton, self.typeButton, stretch=True)
        self.switchCheck = QCheckBox(tr("Troca de indentação nesta foto"))
        self.switchCheck.setToolTip(tr(
            "Marque quando a indentação está sumindo e você fez outra nesta mesma superfície.\n"
            "Meça as duas nesta foto: a antiga dá a altura dela, e a nova vale para as próximas."))
        self.switchCheck.clicked.connect(self.switch_reference)
        section.addWidget(self.switchCheck)
        self.valueRows[NEW] = self._rows_box(section)

    def _rows_box(self, section):
        box = QWidget()
        rows = QVBoxLayout(box)
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(theme.px(7))
        section.addWidget(box)
        return box

    @staticmethod
    def _clear(layout):
        while layout.count():
            old = layout.takeAt(0).widget()
            for field in old.findChildren(QLineEdit):
                field.blockSignals(True)    # Esconder tira o foco, e o campo tentaria gravar de novo
            old.hide()
            old.deleteLater()

    # Linhas da tela

    def wanted_rows(self, name):
        """{grupo: [(medida ou posição da linha sem nome, já foi medida, unidade)]}"""
        if name is None:
            return {OWN: [], NEW: []}
        entry, units = self.photo_entry(name), {m.name: m.unit for m in self.measures}
        own = [(n, True, units[n]) for n in entry[OWN] if n in units]
        own += [(i, True, "") for i in range(len(self.measurements.get(name, [])))]
        needed = self.height_measures()
        own += [(m.name, False, m.unit) for m in needed if m.name not in entry[OWN]]
        switched = self.height_function and self.height_kind == REMAINING and entry['switched']
        return {OWN: own, NEW: [(m.name, m.name in entry[NEW], m.unit) for m in needed] if switched else []}

    def update_measure_rows(self):
        """As linhas da foto mostrada. Só são refeitas se mudaram, para não tirar o foco de um campo."""
        photo = self.current_name()
        wanted = self.wanted_rows(photo)
        if wanted != self.shown_rows:
            self.shown_rows = wanted
            for fields in (self.valueFields, self.valueButtons, self.nameFields, self.trashButtons, self.unitButtons,
                           self.lineValues):
                fields.clear()
            for group, box in self.valueRows.items():
                self._clear(box.layout())
                for source, measured, unit in wanted[group]:
                    row = QWidget()
                    line = QVBoxLayout(row)
                    line.setContentsMargins(0, 0, 0, 0)
                    if isinstance(source, int):
                        self._line_row(line, source)
                    elif measured and group == OWN:
                        self._named_row(line, source, unit)
                    else:
                        self._needed_row(line, (group, source), measured, unit)
                    box.layout().addWidget(row)
                box.setVisible(bool(wanted[group]))
        if photo is None:
            return
        for key, field in self.valueFields.items():
            self._show_in(field, photo, self.value_text(photo, key))
        for key, button in self.valueButtons.items():
            button.setChecked(key == self.target)
        suggestions = self.suggested_names(photo)
        for source, field in self.nameFields.items():
            self._show_in(field, photo, "" if isinstance(source, int) else source)
            field.suggest(suggestions)
        for (field, unit), (a, b) in zip(self.lineValues.values(), self.current_lines()):
            value, text = self.format_line(a, b).rsplit(' ', 1)
            field.setText(value)
            unit.setText(text)

    @staticmethod
    def _show_in(field, photo, text):
        field.setProperty('name', photo)
        field.setProperty('shown', text)
        if field.text() != text:
            field.setText(text)

    def _value_field(self, key=None):
        field = QLineEdit()
        field.setAlignment(Qt.AlignRight)
        field.setFixedWidth(theme.px(78))
        if key is None:
            field.setReadOnly(True)
            field.setFocusPolicy(Qt.NoFocus)
            return field
        share_undo(field)
        field.setPlaceholderText(tr("sem valor"))
        field.editingFinished.connect(self.store_values)
        field.returnPressed.connect(lambda: self.next_value(key))
        self.valueFields[key] = field
        return field

    def _name_field(self, source):
        field = NameEdit()
        share_undo(field)
        field.setMinimumWidth(theme.px(60))
        field.editingFinished.connect(self.store_values)
        self.nameFields[source] = field
        return field

    def _named_row(self, line, name, unit):
        field = self._name_field(name)
        field.setToolTip("\n".join(filter(None, (
            name, self.registry.measures[name].description, tr("Outro nome vale só para a medida desta foto.")))))
        button = self._button(unit or "–", lambda: self.edit_measure(name),
                              tr("Unidade e descrição de {name}, e troca do nome em todas as fotos.", name=name))
        button.setFixedWidth(theme.px(38))
        self.unitButtons[name] = button
        self.trashButtons[OWN, name] = trash = self._trash_button(
            lambda: self.ask_remove((OWN, name)), tr("Apagar a medida {name} desta foto", name=name))
        self._row(line, field, self._value_field((OWN, name)), button, trash)

    def _line_row(self, line, index):
        field = self._name_field(index)
        field.setPlaceholderText(tr("Medida {n}", n=index + 1))
        field.setToolTip(tr("Escreva um nome para usar esta medida em funções."))
        value, unit = self._value_field(), QLabel()
        unit.setFixedWidth(theme.px(38))
        unit.setAlignment(Qt.AlignCenter)
        self.lineValues[index] = value, unit
        self.trashButtons[index] = trash = self._trash_button(
            lambda: self.ask_remove(index), tr("Apagar a medida {n} desta foto", n=index + 1))
        self._row(line, field, value, unit, trash)

    def _needed_row(self, line, key, measured, unit):
        """Uma medida que a função da altura usa: falta nesta foto, ou é da indentação nova."""
        group, name = key
        short = name if len(name) <= 9 else f"{name[:8]}…"
        label = QLabel(tr("{name}, nova", name=short) if group == NEW else short)
        label.setToolTip("\n".join(filter(None, (name, self.registry.measures[name].description,
                                                 tr("Usada pela função {name}.", name=self.height_function)))))
        field = self._value_field(key)
        if measured:
            button = self.trashButtons[key] = self._trash_button(
                lambda: self.ask_remove(key), tr("Apagar a medida {name} desta foto", name=name))
        else:
            button = self.valueButtons[key] = self._button(
                tr("Medir"), lambda: self.toggle_measuring(key),
                tr("Arraste sobre a foto. As medidas que faltam são pedidas em seguida."))
            button.setCheckable(True)
            button.setEnabled(bool(unit))
        self._row(line, label, field, *([QLabel(unit)] if measured else []), button)

    def update_measure_section(self, name):
        """O que há em volta das linhas."""
        entry = self.photo_entry(name)
        # A troca só existe quando o resultado é relativo a uma marca que vai sumindo
        self.switchCheck.setVisible(self.height_function is not None and self.height_kind == REMAINING)
        self.switchCheck.setChecked(entry['switched'])
        first = self.height_function and self.height_kind == REMOVED and self.layer_panel.row() == 0
        self.update_measure_rows()
        self.valuesNote.setText(
            tr("Esta é a primeira foto, com altura 0. A espessura removida começa na segunda.") if first else
            tr("Nenhuma medida. Use Medir e arraste sobre a foto.") if not self.shown_rows[OWN] else
            tr("Dê um nome às medidas que vai usar em funções.") if self.lineValues else "")
        self.valuesNote.setVisible(bool(self.valuesNote.text()))

    # Gravar o que foi escrito

    def store_values(self):
        """Grava os campos editados. Cada campo pertence à foto em sua propriedade name. False se algo não vale."""
        if self.saving:         # Uma pergunta aberta aqui embaixo tira o foco do campo
            return True
        # Comparar com o texto mostrado evita trocar uma medida feita na foto pelo seu valor arredondado
        edited = [(kind, source, field, field.property('name'), field.text().strip())
                  for kind, fields in (('value', self.valueFields), ('name', self.nameFields))
                  for source, field in fields.items()
                  if field.property('name') and field.text().strip() != field.property('shown')]
        if not edited:
            return True
        self.saving, valid, changed = True, True, False
        try:
            for kind, source, field, photo, text in edited:
                if kind == 'name':
                    done = self.give_name(photo, source, text)
                elif text or (source[0] == OWN and source[1] not in self.photo_entry(photo)[OWN]):
                    done = self.type_value(photo, source, text)
                else:
                    self.message.emit(tr("Para apagar a medida, use a lixeira."))
                    done = False
                if done:
                    changed = True
                else:
                    valid = False
                    field.setText(field.property('shown'))
        finally:
            self.saving = False
        if changed:
            self.on_heights_changed()
        return valid

    def type_value(self, name, key, text):
        """Grava um valor digitado. Devolve False, com um aviso, se ele não é um número."""
        try:
            parse_height(text)
        except ValueError:
            self.message.emit(tr("“{text}” não é um número. A medida não foi alterada.", text=text))
            return False
        self.set_value(name, key, {'text': text} if text else None)
        return True

    def give_name(self, photo, source, new):
        """
        Dá um nome à medida de uma foto, ou tira. source: o nome atual, ou a posição de uma sem nome.
        Devolve False, com um aviso, se não dá.
        """
        lines, old = self.measurements.get(photo, []), self.photo_entry(photo)[OWN]
        value = {'line': lines[source]} if isinstance(source, int) else old[source]
        if not new:
            if 'line' not in value:
                self.message.emit(tr("Uma medida digitada precisa de um nome."))
                return False
            del old[source]
            self.measurements.setdefault(photo, []).append(value['line'])
            self.forget_unused(source)
            return True
        try:
            check_name(new)
            if self.function(new):
                raise FormulaError(tr("Já existe uma função chamada {name}.", name=new))
        except FormulaError as error:
            self.message.emit(str(error))
            return False
        if new in old and not self._confirm(tr("Trocar medida"), tr(
                "Esta foto já tem a medida {name}. Trocar pela que você acabou de nomear?", name=new)):
            return False
        if new not in self.registry.measures:
            unit = {} if isinstance(source, int) else {'unit': self.registry.measures[source].unit}
            self.measures = [*self.measures, Measure(new, **unit)]
            self.rebuild_registry()
        if isinstance(source, int):
            del lines[source]
            if not lines:
                del self.measurements[photo]
            self.set_value(photo, (OWN, new), value)
        else:
            old.pop(new, None)
            self.photo_values[photo][OWN] = {new if n == source else n: v for n, v in old.items()}
            self.forget_unused(source)
        return True

    def forget_unused(self, name):
        """Um nome que nenhuma foto, função nem valor usa deixa de ser sugerido."""
        used = any(name in entry[OWN] or name in entry[NEW] for entry in self.photo_values.values())
        used = used or any(r.name == name for f in self.functions for r in self.registry.references(f.name))
        if not used and not any(name in self.registry.value_measures(v) for v in self.values):
            self.measures = [m for m in self.measures if m.name != name]
            self.rebuild_registry()

    def suggested_names(self, photo):
        """Nomes do projeto que faltam nesta foto. Os que ela precisa vêm primeiro."""
        missing = [m.name for m in self.measures if m.name not in self.photo_entry(photo)[OWN]]
        needed = {name for _, name in self.needed_keys()}
        return sorted(missing, key=lambda name: name not in needed)

    # Apagar e digitar

    def _confirm(self, title, text):
        return QMessageBox.question(self, title, text, QMessageBox.Yes | QMessageBox.Cancel,
                                    QMessageBox.Cancel) == QMessageBox.Yes

    def ask_remove(self, source):
        """source: (grupo, medida), ou a posição de uma sem nome."""
        text = (tr("Apagar a medida {n} desta foto?", n=source + 1) if isinstance(source, int) else
                tr("Apagar a medida {name} desta foto? As outras fotos não mudam.", name=source[1]))
        if self._confirm(tr("Apagar medida"), text + "\n\n" + tr("Para voltar atrás, use Editar > Desfazer (Ctrl+Z).")):
            self.remove_value(source)

    def remove_value(self, source):
        if isinstance(source, int):
            self.remove_measurement(source)
            return
        self.set_value(self.current_name(), source, None)
        self.forget_unused(source[1])
        self.on_heights_changed()

    def create_measure(self):
        """Digita uma medida nesta foto, com um nome novo ou um já usado nas outras."""
        self.store_height()
        photo = self.current_name()
        free = [self.registry.measures[name] for name in self.suggested_names(photo)]
        dialog = MeasureDialog(self.taken_names() - {m.name for m in free}, parent=self.window(), existing=free)
        if dialog.exec() != QDialog.Accepted:
            return
        measure = dialog.measure()
        if measure.name not in self.registry.measures:
            self.measures = [*self.measures, measure]
            self.rebuild_registry()
        self.set_value(photo, (OWN, measure.name), {'text': dialog.value_text()})
        self.on_heights_changed()

    def value_text(self, name, key):
        group, variable = key
        value = self.photo_entry(name)[group].get(variable)
        if value is None:
            return ""
        if 'text' in value:
            return value['text']
        try:
            return significant(self.measure(self.registry.measures[variable], name, group)[0])
        except FormulaError:    # Sem escala, o que se sabe é o comprimento em px
            return f"{significant(self.measure_pixels(variable, name, group))} px"
