"""
A lista de tratamentos da área Imagens: as linhas na tela e o que cada mudança faz com as fotos.

Com pelo menos uma etapa na lista, untreated_dir guarda as fotos inteiras sem elas, já em cinza, alinhadas
e reduzidas se for o caso. As etapas são refeitas a partir daí. Sem etapas, a pasta fica vazia.
"""
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QDialog, QHBoxLayout, QMenu, QMessageBox, QVBoxLayout, QWidget

import theme
import treatments
from i18n import mark, tr
from image_processing import cut_photos
from treatment_dialog import TreatmentDialog
from treatments import KINDS, Recipe, apply_recipe


class TreatmentListMixin:
    def init_treatments(self):
        self.steps = []             # Etapas, na ordem em que são feitas. Nunca alterada no lugar
        self.backup_steps = []
        # {foto: [polígonos]}, em px da foto inteira atual, da área que ela ocupa depois de alinhada
        self.edges = {}
        self.backup_edges = {}
        self.threshold_of = lambda name: None       # Limiar da foto no volume, dado pela janela

    # Linhas

    def build_step_list(self, section, single):
        """single: a lista da aba Imagem, com o que é feito na foto mostrada."""
        box = QWidget()
        rows = QVBoxLayout(box)
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(theme.px(6))
        section.addWidget(box)
        note = self._note(section, 'warning')
        button = self._button(
            tr("Adicionar só nesta foto") if single else tr("Adicionar tratamento"), lambda: None,
            tr("Escolha um filtro. A prévia aparece antes de aplicar."))
        menu = QMenu(button)
        for kind, info in KINDS.items():
            action = menu.addAction(tr(info.name))
            action.setToolTip(tr(info.tip))
            action.triggered.connect(lambda _, kind=kind: self.ask_step(kind, single))
        menu.setToolTipsVisible(True)
        button.setMenu(menu)
        section.addWidget(button)
        return box, note, button

    def update_step_rows(self):
        name = self.current_name()
        for box, single in ((self.stepBox, False), (self.photoStepBox, True)):
            shown = [(i, s) for i, s in enumerate(self.steps) if s['photo'] == name or s['photo'] is None] if single \
                else [(i, s) for i, s in enumerate(self.steps) if s['photo'] is None]
            shown = shown if name else []
            wanted = (name if single else None, theme.current.dark, shown)
            if getattr(box, 'shown', None) == wanted:
                continue
            box.shown = wanted
            layout = box.layout()
            while layout.count():
                old = layout.takeAt(0).widget()
                old.hide()
                old.deleteLater()
            box.rows = [self._step_row(i, s, single, shown) for i, s in shown]
            for row in box.rows:
                layout.addWidget(row)
            box.setVisible(bool(shown))
        self.update_step_notes()

    def _step_row(self, index, step, single, shown):
        """Uma etapa: ligada ou não, o nome (que abre os ajustes), a ordem e a lixeira."""
        name, own = self.current_name(), step['photo'] is not None
        row = QWidget()
        line = QHBoxLayout(row)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(theme.px(6))
        row.check = QCheckBox()
        row.check.setChecked(step['on'] and (not single or treatments.applies(step, name)))
        row.check.setEnabled(not single or own or step['on'])   # Desligada para todas: não há o que mudar aqui
        row.check.setAccessibleName(tr("Ligar ou desligar"))
        row.check.setToolTip(tr("Ligar ou desligar só nesta foto") if single and not own else tr("Ligar ou desligar"))
        row.check.clicked.connect(lambda on: self.switch_step(index, on, name if single and not own else None))
        line.addWidget(row.check)

        text = treatments.describe(step)
        copy = single and not own
        row.button = self._button("", lambda: self.adjust_only_here(index) if copy else self.adjust_step(index), "\n".join((
            text, tr("Clique para ajustar só nesta foto. As outras continuam como estão.") if copy
            else tr("Clique para ajustar."))), 'step')
        width = theme.px(172 if copy else 142)
        row.button.setFixedWidth(width)
        metrics, space = row.button.fontMetrics(), width - theme.px(18)
        fits = metrics.horizontalAdvance(text) <= space     # Os ajustes só aparecem se cabem inteiros
        row.button.setText(text if fits else metrics.elidedText(tr(KINDS[step['kind']].name), Qt.ElideRight, space))
        row.button.setAccessibleName(text)
        line.addWidget(row.button)
        line.addStretch()
        if copy:
            return row

        position = [i for i, _ in shown].index(index)
        row.up = self._button("↑", lambda: self.move_step(index, shown[position - 1][0]), tr("Fazer antes"))
        row.down = self._button("↓", lambda: self.move_step(index, shown[position + 1][0]), tr("Fazer depois"))
        row.up.setEnabled(position > 0)
        row.down.setEnabled(position < len(shown) - 1)
        for button in (row.up, row.down):
            button.setFixedSize(theme.px(24), theme.px(26))
            line.addWidget(button)
        row.trash = self._trash_button(lambda: self.ask_remove_step(index), tr("Apagar o tratamento"))
        line.addWidget(row.trash)
        return row

    def update_step_notes(self):
        names, name = self.names(), self.current_name()
        different = treatments.different_photos(self.steps, names)
        links = ", ".join(f'<a href="{n}" style="color:{theme.current.accent_text}">{Path(n).stem}</a>' for n in different)
        self.stepNote.setText(tr("Tratamento diferente das outras: {names}. O que você medir nelas pode não ser "
                                 "comparável.", names=links))
        self.stepNote.setVisible(bool(different))
        self.photoStepNote.setText(tr("O tratamento desta foto é diferente do das outras. Isso pode mudar a porosidade dela."))
        self.photoStepNote.setVisible(name in different)

    def is_different(self, name):
        return name in treatments.different_photos(self.steps, [name])

    # Escolhas do usuário

    def ask_step(self, kind, only_here=False):
        """Mostra a prévia de uma etapa nova e a acrescenta no fim."""
        name = self.current_name()
        if name is None:
            return
        step = treatments.new_step(kind, name if only_here else None)
        if kind == 'equalize':
            others = [n for n in self.names() if n != name]
            step['params']['reference'] = others[0] if only_here and others else name
        dialog = TreatmentDialog(self, step, len(self.steps), choose_photo=True, parent=self.window())
        if dialog.exec() == QDialog.Accepted:
            self.change_steps([*self.steps, dialog.step()], KINDS[kind].error)

    def adjust_step(self, index):
        dialog = TreatmentDialog(self, self.steps[index], index, replace=True, parent=self.window())
        if dialog.exec() == QDialog.Accepted and dialog.step() != self.steps[index]:
            self.change_steps([*self.steps[:index], dialog.step(), *self.steps[index + 1:]])

    def adjust_only_here(self, index):
        """Troca, só na foto mostrada, uma etapa de todas por uma cópia com outros ajustes."""
        name, common = self.current_name(), self.steps[index]
        copy = {**common, 'photo': name, 'on': True, 'off': []}
        dialog = TreatmentDialog(self, copy, index, replace=True, parent=self.window())
        if dialog.exec() == QDialog.Accepted and dialog.step() != copy:
            without = {**common, 'off': sorted({*common['off'], name})}
            self.change_steps([*self.steps[:index], without, dialog.step(), *self.steps[index + 1:]])

    def switch_step(self, index, on, only=None):
        """Liga ou desliga uma etapa. only: nome da foto, para mudar uma etapa de todas só nela."""
        step = self.steps[index]
        if only is None:
            step = {**step, 'on': bool(on)}
        else:
            off = set(step['off']) - {only} if on else {*step['off'], only}
            step = {**step, 'off': sorted(off)}
        self.change_steps([*self.steps[:index], step, *self.steps[index + 1:]])

    def move_step(self, index, target):
        steps = list(self.steps)
        steps.insert(target, steps.pop(index))
        self.change_steps(steps)

    def ask_remove_step(self, index):
        text = tr("Apagar o tratamento “{name}”?", name=treatments.describe(self.steps[index]))
        if QMessageBox.question(self, tr("Apagar tratamento"), text + "\n\n" + tr(
                "Para voltar atrás, use Editar > Desfazer (Ctrl+Z)."),
                QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel) == QMessageBox.Yes:
            self.remove_step(index)

    def remove_step(self, index):
        self.change_steps([*self.steps[:index], *self.steps[index + 1:]])

    def add_step(self, kind, **params):
        """Acrescenta uma etapa em todas as fotos, sem prévia."""
        self.change_steps([*self.steps, treatments.new_step(kind, **params)], KINDS[kind].error)

    # Fotos

    def base_dir(self):
        """Pasta com as fotos inteiras antes das etapas."""
        return self.untreated_dir if self.steps else self.treated_dir()

    def recipe(self, steps=None, base=None):
        """O tratamento atual, ou com outra lista de etapas."""
        return Recipe(self.steps if steps is None else steps, base or self.base_dir(), self.crop, self.edges)

    def change_steps(self, steps, error_text=mark("Falha ao mudar o tratamento")):
        """Troca a lista e refaz só as fotos que mudam."""
        folder, crop, had = self.treated_dir(), self.crop, bool(self.steps)
        before = self.recipe() if had else None

        def task(progress):
            if not had:
                self.copy_photos(folder, self.untreated_dir)
            old = before or self.recipe([], self.untreated_dir)
            changed = apply_recipe(self.recipe(steps, self.untreated_dir), folder, old, progress)
            if crop:
                cut_photos(folder, self.stack_dir, crop, only=changed)
            if not steps:
                self.clear_folder(self.untreated_dir)

        def finish():
            self.steps = steps

        return self.work(error_text, task, finish)
