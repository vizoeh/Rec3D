"""Desfazer e Refazer, com a janela real."""
import os
import sys

import cv2
import numpy as np
import pytest

if sys.platform.startswith('linux') and not os.environ.get('DISPLAY'):
    pytest.skip('sem tela disponível', allow_module_level=True)

from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QMessageBox

import main
import photos
import undo
from test_window import app, open_folder, source, type_heights, window  # noqa: F401 (fixtures)


@pytest.fixture
def page(window, source):
    open_folder(window, source)
    return window.page_images


def content(page):
    """Todas as fotos de trabalho, nas três pastas."""
    photos.flush()
    return {f"{folder.name}/{f.name}": cv2.imdecode(np.fromfile(str(f), np.uint8), cv2.IMREAD_UNCHANGED)
            for folder in (page.stack_dir, page.backup_dir, page.uncropped_dir, page.untreated_dir) for f in folder.iterdir()}


def same(a, b):
    return a.keys() == b.keys() and all(np.array_equal(a[k], b[k]) for k in a)


def test_cada_tratamento_volta_e_refaz(window, page):
    """Desfaz tudo e refaz tudo: fotos e estado iguais em cada ponto do caminho."""
    page.run_grayscale()
    window.on_scale_defined(0.5, 'μm')
    window.history.clear()
    saw = [(content(page), window.history.snapshot())]
    for step in (page.run_invert, lambda: page.change_crop((20, 10, 400, 300)), page.run_blur,
                 lambda: page.downsample(0.5), lambda: page.delete_photo('01.png'), page.restoreBackup,
                 page.run_equalization, page.undo_crop, page.reload_originals):
        step()
        saw.append((content(page), window.history.snapshot()))
    assert len(window.history.undo_steps) == len(saw) - 1      # Um passo por tratamento, nem mais nem menos
    for photos_before, state in reversed(saw[:-1]):
        window.undo()
        assert same(content(page), photos_before) and window.history.snapshot() == state
    assert not window.history.undo_steps
    window.undo()       # Sem mais passos, nada acontece
    for photos_after, state in saw[1:]:
        window.undo(redo=True)
        assert same(content(page), photos_after) and window.history.snapshot() == state
    assert not window.history.redo_steps


def test_escala_de_cinza_nunca_e_desfeita(window, page):
    page.run_blur()                 # Com cores
    page.change_crop((20, 10, 400, 300))
    type_heights(page, '3')
    window.history.check()
    steps = len(window.history.undo_steps)
    page.run_grayscale()
    assert len(window.history.undo_steps) == steps      # Não é um passo
    while window.history.undo_steps:
        window.undo()
        assert all(image.ndim == 2 for image in content(page).values())
    assert page.crop is None and not page.heights.get('00.png')
    page.reload_originals()         # Só esta traz as cores
    assert content(page)['image_stack/00.png'].ndim == 3


def test_alturas_medidas_ordem_e_escala(window, page):
    type_heights(page, '3', '2')
    history = window.history
    history.check()
    page.imageList.setCurrentRow(2)
    page.set_tool('measure')
    page.add_measurement(QPointF(0, 0), QPointF(30, 40))
    history.check()
    page.move_photo('02.png', 0)
    history.check()
    window.on_scale_defined(0.5, 'μm')
    history.check()
    assert [s.label for s in history.undo_steps][-3:] == [
        "medida na foto", "ordem das fotos", "escala"]
    assert not (undo.History.folder()).exists() or not any(undo.History.folder().iterdir())    # Nenhuma foto copiada
    window.undo()
    assert page.pixel[2] == "px"
    window.undo()
    assert page.names() == ['00.png', '01.png', '02.png'] and page.measurements
    window.undo()
    assert not page.measurements and page.view.tool == 'measure'    # Continua pronto para medir de novo
    window.undo(redo=True)
    assert page.measurements and page.current_name() == '02.png'
    type_heights(page, '9')         # Uma mudança nova acaba com o Refazer
    window.undo(redo=True)
    assert page.heights['00.png'] == '9' and page.names() == ['00.png', '01.png', '02.png']


def test_apagar_foto_volta_com_tudo(window, page, monkeypatch):
    type_heights(page, '3', '2', '1')
    page.imageList.setCurrentRow(1)
    page.add_measurement(QPointF(0, 0), QPointF(30, 40))
    window.show_area(main.VOLUME)
    before = window.page_volume.manager.volume.copy()
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.Yes)
    page.photo_actions['delete'].trigger()
    assert window.page_volume.manager.dims[0] == 2
    window.menus.action("Desfazer").trigger()
    assert np.array_equal(window.page_volume.manager.volume, before)        # O volume na tela acompanha
    assert page.height_values() == [3, 2, 1] and page.current_name() == '01.png' and len(page.current_lines()) == 1


def test_ctrl_z_no_campo_da_altura(window, page, app):
    window.activateWindow()
    assert QTest.qWaitForWindowActive(window)
    page.show_image_tab()
    page.heightEdit.setFocus()
    QTest.keyClicks(page.heightEdit, '7')
    QTest.keyClick(page.heightEdit, Qt.Key_Return)
    assert page.heights['00.png'] == '7' and window.layer_panel.row() == 1
    QTest.keyClicks(page.heightEdit, '5')
    QTest.keyClick(page.heightEdit, Qt.Key_Z, Qt.ControlModifier)      # Primeiro o que está sendo digitado
    assert page.heightEdit.text() == '' and page.heights['00.png'] == '7'
    QTest.keyClick(page.heightEdit, Qt.Key_Z, Qt.ControlModifier)      # Depois a altura já gravada
    assert not page.heights.get('00.png')
    QTest.keyClick(page.heightEdit, Qt.Key_Y, Qt.ControlModifier)
    assert page.heights['00.png'] == '7'


def test_menu_editar_diz_o_que_vai_desfazer(window, page):
    menu, history = window.menus.edit, window.history
    menu.aboutToShow.emit()
    assert [a.isEnabled() for a in menu.actions()] == [False, False]
    menu.aboutToHide.emit()
    page.change_crop((20, 10, 400, 300))
    menu.aboutToShow.emit()
    assert [a.text() for a in menu.actions()] == ["Desfazer: recorte", "Refazer"]
    menu.aboutToHide.emit()
    menu.actions()[0].trigger()
    menu.aboutToShow.emit()
    assert [a.text() for a in menu.actions()] == ["Desfazer", "Refazer: recorte"]
    menu.aboutToHide.emit()
    assert page.crop is None and not history.undo_steps


def test_limite_de_espaco_e_falha_ao_guardar(window, page, monkeypatch):
    monkeypatch.setattr(undo, 'MAX_BYTES', 1)
    page.run_invert()
    page.run_blur()
    assert len(window.history.undo_steps) == 1          # Sempre dá para desfazer o último
    assert len(list(undo.History.folder().glob('v*'))) == 1
    # Disco cheio: o tratamento acontece, e o programa avisa que ele não pode ser desfeito
    told = []
    window.history.failed.connect(told.append)
    monkeypatch.setattr(undo.shutil, 'copy2', lambda *args: (_ for _ in ()).throw(OSError("sem espaço")))
    before = content(page)
    page.run_invert()
    assert not same(content(page), before) and told and not window.history.undo_steps


def test_outro_trabalho_comeca_sem_historia_e_idioma_mantem(window, page, source, tmp_path):
    page.run_invert()
    path = tmp_path / 'a.rec3d'
    assert window.write_project(str(path))
    window.change_language('en')
    new = window.successor
    try:
        before = content(new.page_images)
        new.undo()
        assert not same(content(new.page_images), before) and new.history.redo_steps
        assert new.open_project(str(path))
        assert not new.history.undo_steps and not new.history.redo_steps
    finally:
        from test_window import CLOSED
        main.apply_language('pt')
        new.page_volume.plotter.close()
        new.saved_signature = new.signature()
        new.close()
        CLOSED.append(new)
