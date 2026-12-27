"""Barra de menus, vistas do volume e janelas de ajuda, com a janela real."""
import os
import sys

import numpy as np
import pytest

if sys.platform.startswith('linux') and not os.environ.get('DISPLAY'):
    pytest.skip('sem tela disponível', allow_module_level=True)

from PySide6.QtCore import Qt, QUrl
from PySide6.QtTest import QTest

import help_window
import main
import theme
from test_window import app, open_folder, source, window  # noqa: F401 (fixtures)


def shown(menu):
    """Abre o menu e devolve os textos que podem ser clicados."""
    menu.aboutToShow.emit()
    enabled = {a.text() for a in menu.actions() if a.isEnabled() and not a.isSeparator()}
    menu.aboutToHide.emit()
    return enabled


def test_ordem_e_lugar_da_barra(window):
    assert [a.text() for a in window.menuBar().actions()] == [
        "Arquivo", "Editar", "Exibir", "Ferramentas", "Preferências", "Ajuda"]
    window.show_area(main.IMAGES)
    bottom = window.menuBar().mapToGlobal(window.menuBar().rect().bottomLeft()).y()
    assert window.imagesButton.mapToGlobal(window.imagesButton.rect().topLeft()).y() > bottom


def test_sem_fotos_so_o_que_faz_sentido(window):
    menus = window.menus
    assert shown(menus.file) == {"Novo projeto a partir de uma pasta…", "Abrir projeto…", "Sair"}
    assert shown(menus.tools) == set()
    # Um atalho sem fotos não faz nada
    for text in ("Medir objetos…", "Medir distância", "Funções…", "Salvar projeto", "Área Volume"):
        assert menus.action(text).isEnabled()
        menus.action(text).trigger()
    assert window.screens.currentIndex() == 0 and window.pores_window is None


def test_atalhos_sem_repeticao(window):
    keys = [key for key, _ in window.menus.shortcuts()]
    assert len(keys) == len(set(keys)) > 15


def test_exibir_e_ferramentas(window, source, app):
    open_folder(window, source)
    menus, page, volume = window.menus, window.page_images, window.page_volume
    menus.action("Sobrepor a imagem anterior").trigger()
    assert page.overlayButton.isChecked() and menus.action("Sobrepor a imagem anterior").isChecked()
    page.view.zoom_by(3)
    menus.action("Ajustar à tela").trigger()
    assert page.view.fitted
    menus.action("Inverter os voxels: ver a parte escura").trigger()      # Só vale no modo Voxels
    assert not volume.invertCheck.isChecked() and not menus.action("Inverter os voxels: ver a parte escura").isChecked()
    window.activateWindow()
    assert QTest.qWaitForWindowActive(window)
    QTest.keyClick(window, Qt.Key_D, Qt.ControlModifier)
    assert page.view.tool == 'measure'

    menus.action("Área Volume").trigger()
    assert window.areas.currentIndex() == main.VOLUME
    menus.action("Medir distância").trigger()
    assert volume.measurement_tool.measuring
    menus.action("Medir distância").trigger()
    page.run_grayscale()
    window.update_volume()
    menus.action("Voxels").trigger()
    menus.action("Inverter os voxels: ver a parte escura").trigger()
    assert volume.btn_voxel_mode.isChecked() and volume.voxel_inverted
    menus.action("Recorte").trigger()      # Leva para a área em que funciona
    assert window.areas.currentIndex() == main.IMAGES and page.view.tool == 'crop'


def test_vista_de_topo_e_igual_a_foto(window, source):
    """A primeira foto aparece no volume na mesma posição da área Imagens, e as outras vistas não a giram."""
    open_folder(window, source)
    window.show_area(main.VOLUME)
    camera = window.page_volume.plotter.camera
    right = {"Topo (primeira foto)": (-1, 0, 0), "Frente": (-1, 0, 0), "Trás": (1, 0, 0),
             "Direita": (0, -1, 0), "Esquerda": (0, 1, 0)}      # X do volume é o contrário do da foto
    for text, expected in right.items():
        window.menus.action(text).trigger()
        forward = np.array(camera.focal_point) - np.array(camera.position)
        side = np.cross(forward / np.linalg.norm(forward), camera.up)
        assert side == pytest.approx(expected, abs=1e-6), text
    window.menus.action("Topo (primeira foto)").trigger()
    assert camera.up == pytest.approx((0, -1, 0))       # A primeira linha da foto (y = 0) fica em cima


def test_documentacao(window, app):
    window.menus.action("Funções: guia completo").trigger()
    viewer = window.document_window
    assert viewer.isVisible() and viewer.index.count() > 5 and viewer.windowTitle() == "Funções do Rec3D"
    viewer.index.setCurrentRow(viewer.index.count() - 1)
    app.processEvents()
    assert viewer.browser.verticalScrollBar().value() > 0
    viewer.search.setText("Vickers")
    viewer.find_next()
    assert viewer.browser.textCursor().selectedText() == "Vickers"
    viewer.search.setText("palavra que não existe")
    viewer.find_next()
    assert viewer.searchNote.text()
    # Os links entre os textos abrem na mesma janela; um caminho de fora de docs/, não
    viewer.open_link(QUrl('medidas-por-foto.md'))
    assert "Medidas por foto" in viewer.windowTitle()
    viewer.open_link(QUrl('../README.md'))
    assert "Medidas por foto" in viewer.windowTitle()
    window.menus.action("Como medir objetos").trigger()
    assert window.document_window is viewer and "objetos" in viewer.windowTitle()
    viewer.close()


def test_sobre_e_atalhos(window, monkeypatch):
    about = help_window.AboutDialog(window)
    assert help_window.VERSION in about.citationLabel.text() and "github.com/vizoeh/Rec3D" in help_window.bibtex()
    opened = []
    monkeypatch.setattr(help_window.QDialog, 'exec', lambda dialog: opened.append(
        dialog.findChild(help_window.QTextBrowser).toPlainText()))
    window.menus.action("Atalhos do teclado e do mouse").trigger()
    assert "Ctrl+M" in opened[0] and "Medir objetos" in opened[0]


def test_modo_escuro_pelo_menu(window):
    action = window.menus.action("Modo escuro")
    action.trigger()
    assert theme.current.dark and action.isChecked()
    action.trigger()
    assert not theme.current.dark and not action.isChecked()
