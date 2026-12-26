"""Janela dos poros e exportação, na janela principal."""
import csv
import os
import sys

import cv2
import numpy as np
import pytest

if sys.platform.startswith('linux') and not os.environ.get('DISPLAY'):
    pytest.skip('sem tela disponível', allow_module_level=True)

from PySide6.QtCore import QRectF, Qt
from PySide6.QtWidgets import QFileDialog, QMessageBox

from export_dialog import IMAGE, MESH, VOLUME, ExportDialog
from test_window import CLOSED, app, window  # noqa: F401


@pytest.fixture
def pores(window, tmp_path):
    """Janela aberta sobre 6 fotos de 120 x 160 com três poros, 0,5 μm/px e 1 μm por camada."""
    folder = tmp_path / 'amostra'
    folder.mkdir()
    for i in range(6):
        photo = np.full((120, 160), 200, np.uint8)
        if 1 <= i <= 4:
            photo[20:40, 30:60] = 20
        if 2 <= i <= 3:
            photo[80:90, 100:110] = 20
        if i == 0:
            photo[60:66, 20:26] = 20
        cv2.imwrite(str(folder / f'{i:02}.png'), photo)
    window.page_images.open_folder(folder)
    volume = window.page_volume
    volume.threshold_spin.setValue(100)
    volume.real_geometry = lambda: (0.5, 0.5, np.ones(6), 'μm')
    window.open_pores()
    yield window.pores_window
    window.set_pores_state()


def test_mede_e_mostra(pores):
    pores.measure()
    assert len(pores.analysis) == 3
    assert pores.analysis.pores['volume'].tolist() == [600, 50, 9]
    assert "Porosidade" in pores.resultLabel.text() and "95" in pores.resultLabel.text()
    assert "Volume de cada poro" in pores.reliabilityLabel.text()
    pores.layerSlider.setValue(2)
    pores.pick(105, 85)
    assert pores.selected == 2 and pores.tabs.currentIndex() == 1
    pores.table.sortByColumn(2, Qt.AscendingOrder)
    assert pores.table_model.number(0) == 3
    pores.table.selectRow(0)
    assert pores.selected == 3 and pores.layerSlider.value() == 0


def test_mudar_o_limiar_descarta_o_resultado(pores, window):
    pores.measure()
    window.page_volume.threshold_spin.setValue(90)
    assert pores.analysis is None and pores.thresholdSpin.value() == 90
    pores.thresholdSpin.setValue(110)
    assert window.page_volume.threshold_spin.value() == 110


def test_sem_escala_explica_o_que_falta(pores, window):
    window.page_volume.real_geometry = lambda: None
    pores.measure()
    assert pores.analysis is None and "tamanho do pixel" in pores.noteLabel.text()
    assert not pores.exportButton.isEnabled()


def test_ignorar_e_regioes_voltam_com_o_projeto(pores, window, tmp_path):
    pores.measure()
    pores.table.selectRow(0)
    pores.ignoreButton.click()
    assert pores.ignored == {1} and pores.summary['count'] == 2
    pores.add_region(QRectF(95, 75, 20, 20))
    pores.measure()
    assert pores.ignored == {1} and len(pores.analysis) == 2
    path = tmp_path / 'p.rec3d'
    assert window.write_project(path)
    window.set_pores_state()
    assert window.pores_state['regions'] == []
    assert window.open_project(path) and window.pores_window is None
    window.open_pores()
    window.pores_window.measure()
    assert window.pores_window.ignored == {1} and len(window.pores_window.analysis) == 2


def test_marcas_acompanham_o_recorte(pores, window):
    pores.measure()
    pores.table.selectRow(0)
    pores.ignoreButton.click()
    pores.add_region(QRectF(95, 75, 20, 20))
    page = window.page_images
    from image_processing import apply_crop
    from images_area import translation
    assert page.work("erro", lambda progress: apply_crop(page.stack_dir, 10, 5, 140, 110, progress),
                     lambda: page.move_frames(translation(-10, -5)))
    pores.load_photos()
    assert pores.regions() == [(85, 70, 105, 90)]
    pores.measure()
    assert len(pores.analysis) == 2 and pores.ignored == {1}


def test_botao_da_area_volume_e_histograma(pores, window):
    volume = window.page_volume
    pores.close()
    volume.pores_requested.emit()
    opened = window.pores_window
    assert opened is not pores and opened.isVisible()
    opened.measure()
    volume.preview_threshold(60)        # Arrasta o limiar no histograma e solta
    volume.histogram.released.emit()
    assert opened.thresholdSpin.value() == 60 and opened.analysis is None


def test_usa_a_escala_e_a_unidade_das_alturas(pores, window):
    volume, images = window.page_volume, window.page_images
    del volume.real_geometry
    images.fill_uniform()
    volume.set_pixel_size(0.5, 'μm')
    pores.measure()
    assert pores.analysis is None                       # Falta a unidade das alturas
    images.unitCombo.setCurrentIndex(images.unitCombo.findData('μm'))
    pores.measure()
    assert pores.analysis.pores['volume'][0] == pytest.approx(600)


def test_medida_so_dentro_dos_cortes(pores, window):
    slider = window.page_volume.sliders['z']
    slider.setValue((0, slider.maximum() // 2))
    pores.measure()
    assert pores.analysis.pores['volume'].tolist() == [300, 25, 9]


def test_projeto_antigo_abre_sem_os_poros(window):
    window.set_pores_state(None)
    assert window.pores_state['skip_marks'] is True and window.pores_state['ignored'] == []


def test_exportar_dos_poros(pores, tmp_path, monkeypatch):
    pores.measure()
    paths = {'t': tmp_path / 't.csv', 'm': tmp_path / 'm.tif', 's': tmp_path / 's.stl'}
    for key, run in (('t', pores.export_tables), ('m', pores.export_labels), ('s', pores.export_mesh)):
        monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *args, key=key: (str(paths[key]), ''))
        run()
        assert paths[key].stat().st_size > 0
    with open(paths['t'], encoding='utf-8-sig', newline='') as file:
        rows = list(csv.reader(file, delimiter=';'))
    assert len(rows) == 4 and rows[1][1] == '600'
    assert (tmp_path / 't_camadas.csv').exists() and (tmp_path / 't_resumo.csv').exists()
    # Não substitui as outras duas tabelas sem perguntar
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *args: (str(paths['t']), ''))
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.No)
    (tmp_path / 't_camadas.csv').write_text('meu')
    pores.export_tables()
    assert (tmp_path / 't_camadas.csv').read_text() == 'meu'


def test_exportar_volume_malha_e_imagem(pores, window, tmp_path):
    dialog = ExportDialog(window.page_volume, window.page_images, window)
    CLOSED.append(dialog)
    dialog.scale.setValue(2)
    for kind, name in ((VOLUME, 'v.tif'), (MESH, 'm.ply'), (IMAGE, 'i.png')):
        dialog.kind.setCurrentIndex(kind)
        assert dialog.write(kind, tmp_path / name) and (tmp_path / name).stat().st_size > 0
    width = window.page_volume.plotter.window_size[0]
    assert cv2.imread(str(tmp_path / 'i.png'), cv2.IMREAD_UNCHANGED).shape[1:] == (2 * width, 4)
    dialog.kind.setCurrentIndex(VOLUME)
    dialog.layout_combo.setCurrentIndex(1)
    assert dialog.write(VOLUME, tmp_path / 'fotos.tif') and (tmp_path / 'fotos_espessuras.csv').exists()


def test_medir_com_dados_faltando(window, tmp_path, monkeypatch):
    """Fotos coloridas, sem escala, alturas ou unidade: o botão explica, e dá para resolver ali mesmo."""
    folder = tmp_path / 'coloridas'
    folder.mkdir()
    for i in range(4):
        photo = np.full((120, 160, 3), (190, 200, 210), np.uint8)
        photo[20:40, 30:60] = 20
        cv2.imwrite(str(folder / f'{i:02}.png'), photo)
    window.page_images.open_folder(folder)
    window.open_pores()
    pores, shown = window.pores_window, []
    monkeypatch.setattr(QMessageBox, 'information', lambda *args: shown.append(args[2]))
    pores.measureButton.click()
    assert len(shown) == 1 and "coloridas" in shown[0] and "tamanho do pixel" in shown[0]
    assert pores.missing() == {'gray', 'pixel', 'heights', 'unit'}
    pores.grayButton.click()
    pores.pixelSpin.setValue(0.5)
    pores.heightUnit.setCurrentText('μm')
    pores.measureButton.click()
    assert len(shown) == 2 and "alturas das fotos" in shown[1] and pores.missing() == {'heights'}
    assert window.page_images.unitCombo.currentData() == 'μm'

    pores.heightsButton.click()                         # Leva à área Imagens e sai da frente
    assert window.pores_window.volume is None and window.areas.currentIndex() == 0
    window.page_images.fill_uniform()
    window.open_pores()
    pores = window.pores_window
    assert pores.missingBox.isHidden()
    pores.measureButton.click()
    assert len(shown) == 2 and len(pores.analysis) == 1
    window.set_pores_state()


def test_erro_ao_medir_aparece(pores, monkeypatch):
    import pores_window
    shown = []
    monkeypatch.setattr(QMessageBox, 'critical', lambda *args: shown.append(args[2]))
    monkeypatch.setattr(pores_window, 'analyse', lambda *args: 1 / 0)
    pores.measureButton.click()
    assert len(shown) == 1
