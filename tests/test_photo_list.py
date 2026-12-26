"""Ordem das fotos, fotos apagadas, roda do mouse, menu Preferências e cursor de mão, com a janela real."""
import os
import sys

import numpy as np
import pytest

if sys.platform.startswith('linux') and not os.environ.get('DISPLAY'):
    pytest.skip('sem tela disponível', allow_module_level=True)

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

import main
import photos
from test_window import app, open_folder, source, type_heights, window  # noqa: F401 (fixtures)


def spin(view, turn, modifiers=Qt.NoModifier):
    """Gira a roda sobre o meio da foto."""
    port = view.viewport()
    middle = QPointF(port.rect().center())
    QApplication.sendEvent(port, QWheelEvent(
        middle, QPointF(port.mapToGlobal(middle.toPoint())), QPoint(), QPoint(0, turn), Qt.NoButton, modifiers,
        Qt.NoScrollPhase, False))


@pytest.fixture
def page(window, source):
    open_folder(window, source)
    return window.page_images


def test_roda_troca_de_foto_e_ctrl_da_zoom(window, page):
    view, zoom = page.view, page.view.zoom()
    for turn, row in ((-120, 1), (-120, 2), (-120, 2), (120, 1), (240, 0)):     # Para nas pontas da lista
        spin(view, turn)
        assert window.layer_panel.row() == row
    for _ in range(3):      # Um touchpad manda passos menores: três de 40 são um da roda
        assert window.layer_panel.row() == 0
        spin(view, -40)
    assert window.layer_panel.row() == 1 and view.zoom() == zoom
    spin(view, 120, Qt.ControlModifier)
    assert window.layer_panel.row() == 1 and view.zoom() == pytest.approx(zoom * 1.2)
    # Com uma ponta da medida marcada, trocar de foto a perderia
    page.set_tool('measure')
    QTest.mouseClick(view.viewport(), Qt.LeftButton, pos=view.viewport().rect().center())
    spin(view, -120)
    assert window.layer_panel.row() == 1 and view._draft


def test_mudar_de_lugar_leva_altura_e_medidas(window, page, tmp_path):
    type_heights(page, '0', '10', '25')
    page.imageList.setCurrentRow(2)
    page.add_measurement(QPointF(0, 0), QPointF(30, 40))
    window.show_area(main.VOLUME)
    before = window.page_volume.manager.volume.copy()
    page.photo_actions['previous'].trigger()    # Com o volume na tela: ele acompanha
    assert page.names() == ['00.png', '02.png', '01.png'] and window.layer_panel.row() == 1
    assert page.height_values() == [0, 25, 10] and len(page.current_lines()) == 1
    assert np.array_equal(window.page_volume.manager.volume, before[[0, 2, 1]])
    assert [f.name for f in photos.list_photos(page.stack_dir)] == page.names()
    # O aviso de altura fora de ordem aparece, em vez de um volume errado sem explicação
    assert page.heightNote.text() or images_warning(window)

    # Salvar, abrir e trocar de idioma mantêm a ordem
    path = tmp_path / 'ordem.rec3d'
    assert window.write_project(str(path))
    page.photo_actions['sort'].trigger()
    assert page.names() == ['00.png', '01.png', '02.png'] and not page.order
    assert page.current_name() == '02.png'
    assert window.open_project(str(path))
    assert page.names() == ['00.png', '02.png', '01.png']
    # Outra pasta começa na ordem dos nomes
    other = tmp_path / 'outra'
    other.mkdir()
    for file in page.files():
        (other / file.name).write_bytes(file.read_bytes())
    open_folder(window, other)
    assert page.names() == ['00.png', '01.png', '02.png']


def images_warning(window):
    from layer_panel import WARNING
    return any(window.layer_panel.imageList.item(i).data(WARNING) for i in range(3))


def test_apagar_foto_e_trazer_de_volta(window, page, source, monkeypatch):
    type_heights(page, '0', '10', '25')
    page.change_crop((10, 10, 300, 200))
    page.downsample(0.5)            # Com recorte e redução, a foto existe em três pastas
    page.imageList.setCurrentRow(1)
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.Cancel)
    page.photo_actions['delete'].trigger()
    assert len(page.names()) == 3
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.Yes)
    page.photo_actions['delete'].trigger()
    assert page.names() == ['00.png', '02.png'] and page.height_values() == [0, 25]
    assert not any((folder / '01.png').exists() for folder in (page.stack_dir, page.backup_dir, page.uncropped_dir))
    assert (source / '01.png').exists()         # A original não é tocada
    page.undo_crop()
    page.restoreBackup()
    assert page.names() == ['00.png', '02.png']
    window.show_area(main.VOLUME)
    assert window.page_volume.manager.dims[0] == 2
    page.reload_originals()
    assert page.names() == ['00.png', '01.png', '02.png'] and page.height_values() == [0, 10, 25]
    # A última foto não pode ser apagada
    page.delete_photo('00.png')
    page.delete_photo('01.png')
    page.update_photo_menu()
    assert not page.photo_actions['delete'].isEnabled()
    page.photo_actions['delete'].trigger()
    assert page.names() == ['02.png']


def test_clique_direito_abre_o_menu(window, page, app):
    port = page.view.viewport()
    middle = port.rect().center()
    QTest.mousePress(port, Qt.RightButton, pos=middle)
    QTest.mouseMove(port, middle + QPoint(40, 0))
    QTest.mouseRelease(port, Qt.RightButton, pos=middle + QPoint(40, 0))
    assert not page.photoMenu.isVisible()       # Arrastar com o direito continua movendo a foto
    QTest.mouseClick(port, Qt.RightButton, pos=middle)
    assert page.photoMenu.isVisible() and not page.photo_actions['previous'].isEnabled()
    page.photoMenu.close()
    window.layer_panel._on_menu(page.imageList.visualItemRect(page.imageList.item(2)).center())
    assert window.layer_panel.row() == 2 and page.photoMenu.isVisible()
    assert not page.photo_actions['next'].isEnabled() and page.photo_actions['previous'].isEnabled()
    page.photoMenu.close()


def test_menu_preferencias(window):
    assert [a.text() for a in window.preferencesMenu.actions()] == ["Modo escuro", "Idioma / Language"]
    layout = window.fileButton.parentWidget().layout().itemAtPosition(0, 0).layout()
    assert layout.indexOf(window.preferencesButton) == layout.indexOf(window.fileButton) + 1


def test_cursor_de_mao(window, page):
    volume = window.page_volume
    for widget in (window.fileButton, window.saveButton, page.alignButton, page.barUnit, page.imageList.viewport(),
                   volume.invertCheck, volume.sliders['x'], window.fileMenu, window.start_page.newButton):
        assert widget.cursor().shape() == Qt.PointingHandCursor, widget
    assert page.uncropButton.cursor().shape() == Qt.ArrowCursor     # Desativado
    page.change_crop((10, 10, 300, 200))
    assert page.uncropButton.cursor().shape() == Qt.PointingHandCursor
    # Quem já tinha um cursor próprio continua com ele
    assert volume.histogram.cursor().shape() == Qt.SizeHorCursor
    assert page.view.viewport().cursor().shape() == Qt.OpenHandCursor
