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
    assert "Volume de cada objeto" in pores.reliabilityLabel.text()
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
    assert window.pores_state['skip_marks'] is True and window.pores_state['phases'][0]['ignored'] == []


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
    import phases
    shown = []
    monkeypatch.setattr(QMessageBox, 'critical', lambda *args: shown.append(args[2]))
    monkeypatch.setattr(phases, 'analyse', lambda *args: 1 / 0)
    pores.measureButton.click()
    assert len(shown) == 1


def test_limiar_so_de_uma_foto(pores, window, tmp_path):
    """A janela, os voxels, a malha, as tabelas e o projeto usam o mesmo limiar para cada foto."""
    volume = window.page_volume
    photos = volume.manager.volume

    def shown():
        volume.set_voxel_mode(True)
        volume.update_histogram()
        return volume._generate_voxel_mesh()[1]['solid']

    pores.layerSlider.setValue(2)
    pores.measure()
    pores.ownCheck.click()                              # Parte do valor em uso: nada mudou ainda
    assert volume.own_thresholds == {'02.png': 100} and pores.analysis is not None
    pores.thresholdSpin.setValue(10)
    assert pores.analysis is None and volume.threshold_spin.value() == 100
    assert '02' in pores.ownList.text() and "(10)" in pores.ownList.text()

    pores.layerSlider.setValue(3)                       # Outra foto segue o geral
    assert not pores.ownCheck.isChecked() and pores.thresholdSpin.value() == 100
    pores.thresholdSpin.setValue(110)
    assert volume.threshold_spin.value() == 110 and volume.own_thresholds == {'02.png': 10}
    pores.ownList.linkActivated.emit('2')
    assert pores.ownCheck.isChecked() and pores.thresholdSpin.value() == 10

    pores.measure()                                     # Na foto 02 nada é mais escuro que 10
    assert pores.analysis.summary()['layer_fraction'][2] == 0
    levels = np.array([110, 110, 10, 110, 110, 110])[:, None, None]
    assert shown() == pytest.approx((photos >= levels).mean())
    assert volume.histogram.fraction() == pytest.approx(shown())
    volume.invertCheck.setChecked(True)
    assert shown() == pytest.approx((photos < levels).mean())
    volume.invertCheck.setChecked(False)
    assert not volume.ownNote.isHidden()
    dialog = ExportDialog(volume, window.page_images, window)
    CLOSED.append(dialog)
    dialog.kind.setCurrentIndex(MESH)
    assert "próprio" in dialog.note.text() and dialog.write(MESH, tmp_path / 'm.ply')

    pores.write_tables(*(tmp_path / f'{name}.csv' for name in 'abc'))
    with open(tmp_path / 'b.csv', encoding='utf-8-sig', newline='') as file:
        assert [row[-2:] for row in csv.reader(file, delimiter=';')][2:5] == [['110', 'não'], ['10', 'sim'], ['110', 'não']]
    assert "Fotos com limiar próprio" in pores.resultLabel.text()

    path = tmp_path / 'p.rec3d'
    assert window.write_project(path)
    volume.clear_own_thresholds()
    assert window.open_project(path) and volume.own_layers() == {2: 10}
    window.open_pores()
    opened = window.pores_window
    opened.layerSlider.setValue(2)
    opened.ownCheck.click()                             # Desligar volta ao geral; ligar de novo devolve o valor
    assert volume.own_thresholds == {} and opened.thresholdSpin.value() == 110 and opened.clearOwnButton.isHidden()
    opened.ownCheck.click()
    assert volume.own_thresholds == {'02.png': 10}
    opened.clearOwnButton.click()
    assert volume.own_thresholds == {} and not opened.ownCheck.isChecked()


def test_limiar_proprio_acompanha_a_ordem_e_sai_com_a_pasta(pores, window):
    volume, images = window.page_volume, window.page_images
    pores.layerSlider.setValue(2)
    pores.ownCheck.click()
    pores.thresholdSpin.setValue(10)
    images.move_photo('02.png', 0)
    pores.load_photos()
    assert images.names()[0] == '02.png' and volume.own_layers() == {0: 10}
    images.open_folder(images.selected_dir)
    assert volume.own_thresholds == {} and volume.own_layers() == {}


# Fases, objetos encostados e ligações

def test_projeto_de_antes_das_fases(window):
    window.set_pores_state({'bright': True, 'min_voxels': 7, 'skip_marks': False, 'skip_outside': True,
                            'regions': [[1, 2, 3, 4]], 'ignored': [['00.png', 5, 6]]})
    state = window.pores_state
    phase, = state['phases']
    assert (phase['kind'], phase['select'], phase['min_voxels']) == ('particles', 'bright', 7)
    assert phase['ignored'] == [['00.png', 5, 6]] and state['regions'] == [[1, 2, 3, 4]] and not state['skip_marks']


def test_varias_fases(pores, window, tmp_path, monkeypatch):
    for photo in window.page_volume.manager.volume[2:4]:
        photo[60:80, 120:150] = 130                     # Uma inclusão cinza
    pores.measure()
    dark = pores.analysis
    pores.addPhaseButton.click()
    assert (pores.phase['low'], pores.phase['high']) == (100, 255) and pores.analysis is None
    assert not pores.thresholdBox.isVisibleTo(pores) and pores.bandBox.isVisibleTo(pores)
    pores.highSpin.setValue(150)
    pores.nameCombo.lineEdit().setText("Carbonetos")
    pores.nameCombo.lineEdit().editingFinished.emit()
    assert pores.phaseList.currentText() == "Carbonetos"
    pores.measure()
    assert pores.analysis.pores['volume'].tolist() == [20 * 30 * 2 * 0.25]
    assert "Carbonetos: <b>1</b>" in pores.resultLabel.text() and "Fração em volume" in pores.resultLabel.text()

    pores.phaseList.setCurrentIndex(0)                  # O resultado da outra continua lá
    assert pores.analysis is dark and pores.thresholdBox.isVisibleTo(pores)
    pores.addPhaseButton.click()
    assert (pores.phase['low'], pores.phase['high']) == (151, 255)
    pores.measureAllButton.click()
    assert len(pores.results) == 3 and pores.tabs.currentIndex() == 4
    fractions = [r.summary['porosity'] + r.summary['noise'] for r in pores.results.values()]
    assert sum(fractions) == pytest.approx(1)
    assert "0 %" in pores.phaseNote.text() and "mais de uma" not in pores.phaseNote.text()
    pores.lowSpin.setValue(140)                         # Agora duas fases disputam os mesmos tons
    assert pores.phase['low'] == 140 and pores.analysis is None and len(pores.results) == 2
    pores.lowSpin.setValue(120)
    pores.measure()
    assert "mais de uma" in pores.phaseNote.text()

    files = [tmp_path / f'{n}.csv' for n in 'abcde']
    pores.write_tables(files[0], files[1], files[2], None, files[4])
    with open(files[4], encoding='utf-8-sig', newline='') as file:
        rows = list(csv.reader(file, delimiter=';'))
    assert [row[:2] for row in rows[1:]] == [['Poros', 'menor que 100'], ['Carbonetos', '100 a 150'], ['Objetos', '120 a 255']]

    path = tmp_path / 'p.rec3d'
    assert window.write_project(path)
    window.set_pores_state()
    assert window.open_project(path) and [p['name'] for p in window.pores_state['phases']] == ['', 'Carbonetos', '']
    window.open_pores()
    opened = window.pores_window
    opened.phaseList.setCurrentIndex(1)
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.No)
    opened.deletePhaseButton.click()
    assert opened.phaseList.count() == 3
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.Yes)
    opened.deletePhaseButton.click()
    opened.deletePhaseButton.click()
    assert opened.phaseList.count() == 1 and not opened.deletePhaseButton.isEnabled()


def test_inverter_muda_o_nome_sugerido(pores):
    assert pores.phaseList.currentText() == "Poros"
    pores.invertButton.click()
    assert pores.phaseList.currentText() == "Partículas"
    pores.invertButton.click()
    assert pores.phaseList.currentText() == "Poros"


def test_separar_e_ligacoes(pores, window, tmp_path):
    window.page_volume.manager.volume[:] = 200
    for photo in window.page_volume.manager.volume[1:5]:
        cv2.circle(photo, (60, 60), 15, 20, -1)
        cv2.circle(photo, (86, 60), 15, 20, -1)
    pores.measure()
    assert len(pores.analysis) == 1
    assert "Marque Separar" in pores.connectionLabel.text() and not pores.contactTable.isVisibleTo(pores.tabs.widget(3))
    pores.splitCheck.click()
    assert pores.analysis is None and pores.neckBox.isVisibleTo(pores)
    pores.measure()
    assert pores.summary['count'] == 2 and pores.contact_model.rowCount() == 1
    assert "encostados: 1." in pores.connectionLabel.text()
    neck = 2 * np.sqrt(15 ** 2 - 13 ** 2) * 0.5
    assert pores.analysis.contacts['width'][0] == pytest.approx(neck, abs=1.5)
    pores.write_tables(*(tmp_path / f'{n}.csv' for n in 'abcd'))
    with open(tmp_path / 'd.csv', encoding='utf-8-sig', newline='') as file:
        rows = list(csv.reader(file, delimiter=';'))
    assert len(rows) == 2 and rows[1][:2] == ['1', '2']
    pores.table.selectRow(0)
    pores.ignoreButton.click()
    assert pores.contact_model.rowCount() == 0
    pores.neckSpin.setValue(20)
    pores.measure()
    assert len(pores.analysis) == 1
