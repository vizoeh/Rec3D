"""Troca de idioma com a janela real, e procura de textos que ficaram fora do tr()."""
import json
import os
import re
import sys

import pytest

if sys.platform.startswith('linux') and not os.environ.get('DISPLAY'):
    pytest.skip('sem tela disponível', allow_module_level=True)

from PySide6.QtCore import QPointF
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (QAbstractButton, QComboBox, QDialog, QDoubleSpinBox, QFontComboBox, QGroupBox, QLabel,
                               QLineEdit, QMessageBox, QScrollArea, QSpinBox, QTableWidget, QWidget)

import i18n
import main
import preferences
from alignment_dialog import AlignmentDialog, ManualAlignmentDialog
from dialogs import ScaleDialog
from alignment import compute_alignment
from export_dialog import ExportDialog
from formula_dialog import FunctionDialog
from formula_heights import VICKERS
from functions import Measure, Value
from measure_dialog import MeasureDialog
from treatment_dialog import TreatmentDialog
from treatments import KINDS, new_step
from value_dialog import ValueDialog
from values_table import ValuesTable
from language_menu import apply_language
from test_window import CLOSED, app, open_folder, source, type_heights, window  # noqa: F401 (fixtures)

# Nomes próprios, teclas e formatos, iguais em qualquer idioma
SAME = {'Rec3D', 'fps', 'px²', 'Ctrl', 'Shift', 'csv', 'CSV', 'stack', 'fotos', 'Letter'}


@pytest.fixture(autouse=True)
def portuguese(app):  # noqa: F811
    yield
    apply_language('pt')


@pytest.fixture
def switch(window):  # noqa: F811
    """Troca o idioma e devolve a janela nova."""
    opened = []

    def change(code, old=window):
        old.change_language(code)
        opened.append(old.successor)
        return old.successor
    yield change
    for w in opened:
        w.saved_timer.stop()
        w.page_volume.plotter.close()
        w.hide()
        CLOSED.append(w)


def texts(root):
    """Tudo o que está escrito em root e no que há dentro dele, com as dicas."""
    for w in (root, *root.findChildren(QWidget)):
        yield w.toolTip()
        if w.isWindow():
            yield w.windowTitle()
        if isinstance(w, (QLabel, QAbstractButton)):
            yield w.text()
        elif isinstance(w, QGroupBox):
            yield w.title()
        elif isinstance(w, QLineEdit) and not isinstance(w.parent(), (QSpinBox, QDoubleSpinBox)):
            yield w.placeholderText()
        elif isinstance(w, QComboBox) and not isinstance(w, QFontComboBox):   # Nomes de letras não se traduzem
            yield from (w.itemText(i) for i in range(w.count()))
        elif isinstance(w, (QSpinBox, QDoubleSpinBox)):
            yield from (w.prefix(), w.suffix())
        elif isinstance(w, QTableWidget):
            yield from (w.horizontalHeaderItem(i).text() for i in range(w.columnCount()))
    yield from (a.text() for a in root.findChildren(QAction))


def outside_tr(root, names=()):
    """Palavras que não vieram de tr(), com o idioma fictício que põe cada tradução entre ⟦ ⟧."""
    found = set()
    for text in texts(root):
        left = text
        while re.search(r'⟦[^⟦⟧]*⟧', left):
            left = re.sub(r'⟦[^⟦⟧]*⟧', ' ', left)
        left = re.sub(r'<[^>]*>', ' ', left)
        for name in names:
            left = left.replace(name, ' ')
        if set(re.findall(r'[^\W\d_]{3,}', left)) - SAME:
            found.add(text)
    return found


def test_nenhum_texto_da_tela_fica_sem_tr(window, source, tmp_path, switch):  # noqa: F811
    folder = tmp_path / 'Documents' / 'Rec3D' / 'idiomas'
    folder.mkdir()
    (folder / 'zz.json').write_text(json.dumps({
        'name': 'Rec3D', 'decimal': '.', 'texts': {t: f'⟦{t}⟧' for t in i18n.source_texts()}}), encoding='utf-8')
    w = switch('zz')
    known = [language['name'] for language in i18n.languages().values()] + ['Idioma / Language']
    assert not outside_tr(w, known)                       # Tela inicial, sem fotos

    open_folder(w, source)
    known += [source.name, '.png', 'prof', 'Vickers:']
    assert not outside_tr(w, known)
    type_heights(w.page_images, '0', '5', '3')
    w.page_images.view.set_bar([])
    w.page_images.choose_height(VICKERS)
    w.page_images.put_value(Value('prof1', 'prof'))
    w.page_images.add_measurement(QPointF(0, 0), QPointF(50, 0))
    w.page_images.set_value('00.png', ('values', 'd1'), {'text': '70'})
    w.page_images.imageList.setCurrentRow(0)
    w.page_images.on_heights_changed()
    assert not outside_tr(w, known)
    for kind in ('blur', 'scratches', 'equalize'):
        w.page_images.add_step(kind, reference='00.png')
    w.page_images.switch_step(0, False, only='00.png')
    assert not outside_tr(w, known)
    w.page_images.set_height_function(None)
    w.show_area(main.VOLUME)
    assert not outside_tr(w, known)
    w.page_images.run_grayscale()
    w.show_area(main.VOLUME)
    w.page_volume.set_voxel_mode(True)
    w.open_pores()
    assert not outside_tr(w, known)
    w.set_pores_state()
    w.show_area(main.REPORT)
    assert not outside_tr(w, known)

    stack = w.page_images.stack_dir
    for dialog in (ScaleDialog(stack), AlignmentDialog(aligned := compute_alignment(stack)),
                   ManualAlignmentDialog(aligned.files, aligned.matrices, 1, True, aligned.size),
                   ExportDialog(w.page_volume, w.page_images, w), FunctionDialog(w.page_images), ValuesTable(w.page_images),
                   MeasureDialog((), Measure('d1')), MeasureDialog(()),
                   ValueDialog(w.page_images),
                   *(TreatmentDialog(w.page_images, new_step(kind, reference='00.png'), 0, choose_photo=True)
                     for kind in KINDS)):
        assert not outside_tr(dialog, known)
        dialog.done(QDialog.Rejected)


def test_trocar_o_idioma_continua_o_trabalho(window, source, switch):  # noqa: F811
    open_folder(window, source)
    type_heights(window.page_images, '0', '5', '12,5')
    page = window.page_images
    page.unitCombo.setCurrentIndex(page.unitCombo.findData('μm'))
    window.page_volume.set_pixel_size(0.5, 'μm')
    window.show_area(main.VOLUME)
    window.page_volume.sliders['x'].setValue((10, 60))
    window.layer_panel.imageList.setCurrentRow(2)
    before, camera = window.get_state(), window.page_volume.get_camera()

    new = switch('en')
    assert not window.isVisible() and new.isVisible()
    assert new.get_state() == before
    assert new.page_volume.get_camera() == [pytest.approx(v) for v in camera]
    assert new.areas.currentIndex() == main.VOLUME and new.layer_panel.row() == 2
    assert new.savedLabel.text() == 'unsaved changes'     # Trocar o idioma não salva nem perde nada
    assert new.saveButton.text() == 'Save project'
    assert new.scaleLabel.text() == '0.5 μm/px'
    assert new.page_images.barValue.textFromValue(1.5) == '1.500'
    assert preferences.load()['language'] == 'en'

    back = switch('pt', new)
    assert back.get_state() == before
    assert back.saveButton.text() == 'Salvar projeto' and back.scaleLabel.text() == '0,5 μm/px'


def test_nao_troca_no_meio_de_um_trabalho(window, source, monkeypatch):  # noqa: F811
    open_folder(window, source)
    monkeypatch.setattr(main.background, 'is_running', lambda: True)
    window.change_language('en')
    assert i18n.current() == 'pt' and getattr(window, 'successor', None) is None


def test_troca_descarta_a_malha_que_estava_sendo_feita(window, source, switch, app):  # noqa: F811
    open_folder(window, source)
    window.page_images.run_grayscale()
    window.show_area(main.VOLUME)
    builder = window.page_volume.voxel_builder
    builder._timer.start(50)
    switch('en')
    assert not builder.is_busy()


def test_projeto_salvo_continua_salvo(window, source, tmp_path, switch):  # noqa: F811
    open_folder(window, source)
    window.write_project(tmp_path / 'amostra.rec3d')
    new = switch('en')
    assert new.project_path == window.project_path
    assert new.signature() == new.saved_signature and new.savedLabel.text() == 'saved'
    new.show_start()
    assert '3 images, no heights' in new.start_page.recent.itemAt(0).widget().text()


def test_botoes_das_perguntas(app):  # noqa: F811
    for code, expected in (('pt', 'Descartar'), ('en', 'Discard')):
        apply_language(code)
        box = QMessageBox(QMessageBox.Question, '', '', QMessageBox.Save | QMessageBox.Discard)
        assert box.button(QMessageBox.Discard).text() == expected


@pytest.mark.parametrize('code', [code for code in i18n.languages()])
def test_textos_cabem_nos_paineis(code, window, source, switch):  # noqa: F811
    """Os painéis não rolam para o lado: o que passa da largura fica cortado."""
    w = window if code == 'pt' else switch(code)
    open_folder(w, source)
    w.page_images.run_grayscale()
    w.page_images.choose_height(VICKERS)
    w.page_images.switch_reference(True)
    w.page_images.set_value('00.png', ('values', 'd1'), {'text': '70'})
    w.page_images.set_value('00.png', ('new', 'd1'), {'text': '70'})
    w.page_images.put_value(Value('profundidade_1', 'prof'))
    w.page_images.add_measurement(QPointF(0, 0), QPointF(50, 0))
    for kind in KINDS:
        w.page_images.add_step(kind, reference='01.png')
    w.page_images.change_steps([*w.page_images.steps, new_step('scratches', '00.png')])
    w.open_pores()
    for area in w.findChildren(QScrollArea):
        if area.maximumWidth() < 1000 or area.parent() is w.page_images.pages:
            width = min(area.maximumWidth(), w.page_images.pages.width()) - area.verticalScrollBar().sizeHint().width()
            body = area.widget()
            assert body.minimumSizeHint().width() <= width, body.findChildren(QLabel)[0].text()
    w.set_pores_state()
