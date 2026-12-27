"""Área Imagens, tela inicial e modo escuro, com a janela real."""
import json
import os
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

if sys.platform.startswith('linux') and not os.environ.get('DISPLAY'):
    pytest.skip('sem tela disponível', allow_module_level=True)

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog

import images_area
import main
import preferences
import theme
from images_area import fill_missing, height_warnings, number, significant
from project import save_project
from test_window import app, open_folder, source, type_heights, window  # noqa: F401 (fixtures)


def drag(view, start, end):
    """Arrasta o mouse entre dois pontos da foto, como o usuário."""
    a, b = (view.mapFromScene(QPointF(*p)) for p in (start, end))
    port = view.viewport()
    QTest.mousePress(port, Qt.LeftButton, pos=a)
    for p in ((a + b) / 2, b):
        QApplication.sendEvent(port, QMouseEvent(
            QEvent.MouseMove, QPointF(p), QPointF(port.mapToGlobal(p)), Qt.NoButton, Qt.LeftButton, Qt.NoModifier))
    QTest.mouseRelease(port, Qt.LeftButton, pos=b)


def ends(page):
    return np.array([[(p.x(), p.y()) for p in line] for line in page.current_lines()])


# Contas

def test_avisos_de_altura():
    assert height_warnings([None, None]) == [None, None]          # Nada preenchido ainda
    assert height_warnings([3, 2, 1]) == height_warnings([1, 2, 3]) == [None] * 3
    warnings = height_warnings([10, 9, 9, None, 9.5, 8])
    assert [bool(w) for w in warnings] == [False, False, True, True, True, False]


def test_altura_que_falta_fica_entre_as_vizinhas():
    assert fill_missing([10, None, None, 4]) == [10, 8, 6, 4]
    assert fill_missing([None, 5, None]) == [5, 5, 5]
    assert fill_missing([None, None]) == [0, 0]


def test_numeros():
    assert (number(0.585), number(12.0), number(-0.0001)) == ('0,585', '12', '0')
    assert (significant(0.58140), significant(260.31), significant(0.000123456)) == ('0,5814', '260,3', '0,0001235')
    assert significant(12345.6) == '12346'


# Medidas

def test_medida_na_foto_acompanha_as_mudancas(window, source, monkeypatch):
    open_folder(window, source)
    page = window.page_images
    window.page_volume.set_pixel_size(0.5, 'μm')
    page.set_tool('measure')
    drag(page.view, (200, 150), (600, 450))
    assert ends(page) == pytest.approx(np.array([[(200, 150), (600, 450)]]), abs=3)
    text = page.view.lines[0][2]
    assert float(text.split()[0].replace(',', '.')) == pytest.approx(250, abs=3) and text.endswith('μm')
    before = ends(page)

    page.view.set_crop(QRectF(100, 50, 700, 500))
    page.apply_crop()
    assert ends(page) == pytest.approx(before - (100, 50))
    page.downsample(0.5)
    assert ends(page) == pytest.approx((before - (100, 50)) / 2)
    assert page.view.lines[0][2] == text                          # Mesma distância real
    page.restoreBackup()
    assert ends(page) == pytest.approx(before - (100, 50))
    page.reloadButton.click()
    assert ends(page) == pytest.approx(before)
    page.remove_measurement(0)
    assert not page.current_lines() and not page.measurements


def test_medida_segue_o_mesmo_ponto_depois_de_alinhar(window, source, monkeypatch):
    open_folder(window, source)
    page = window.page_images
    page.imageList.setCurrentRow(1)
    image = cv2.imread(str(page.current_path()), 0)
    y, x = 350, 480
    page.add_measurement(QPointF(x, y), QPointF(x + 100, y))
    monkeypatch.setattr(images_area.AlignmentDialog, 'exec', lambda self: QDialog.Accepted)
    page.alignButton.click()
    (nx, ny), _ = ends(page)[0]
    assert np.hypot(nx - x, ny - y) > 5                           # O alinhamento moveu a foto
    aligned = cv2.imread(str(page.current_path()), 0)
    found = cv2.matchTemplate(aligned, image[y - 20:y + 20, x - 20:x + 20], cv2.TM_CCOEFF_NORMED)
    best = np.unravel_index(found.argmax(), found.shape)
    assert (nx - 20, ny - 20) == pytest.approx(best[::-1], abs=2)
    assert page.alignment['01.png']['status'] == 'OK'
    assert window.alignLabel.text().startswith('Alinhadas')


# Recorte

def test_recorte_desenhado_e_ajustado(window, source):
    open_folder(window, source)
    page, view = window.page_images, window.page_images.view
    page.set_tool('crop')
    assert not page.cropApply.isEnabled()
    drag(view, (700, 500), (200, 100))                            # De baixo para cima também vale
    assert view.crop_box() == pytest.approx((200, 100, 500, 400), abs=3)
    drag(view, (700, 300), (800, 300))                            # Puxa a borda direita
    assert view.crop_box() == pytest.approx((200, 100, 600, 400), abs=5)
    drag(view, (500, 300), (450, 320))                            # Move o recorte inteiro
    assert view.crop_box() == pytest.approx((150, 120, 600, 400), abs=5)
    page.imageList.setCurrentRow(2)
    box = view.crop_box()                                         # Trocar de foto mantém o recorte
    before = cv2.imread(str(page.current_path()), -1)
    page.cropApply.click()
    x, y, w, h = box
    assert np.array_equal(cv2.imread(str(page.current_path()), -1), before[y:y + h, x:x + w])


def test_recorte_nao_sai_da_foto(window, source):
    open_folder(window, source)
    page, view = window.page_images, window.page_images.view
    area = view.area()
    page.set_tool('crop')
    drag(view, (100, 100), (area.width() + 300, area.height() + 300))
    x, y, w, h = view.crop_box()
    assert (x + w, y + h) == (area.width(), area.height())


def test_zoom_mantem_o_ponto_e_a_foto_seguinte_o_zoom(window, source):
    open_folder(window, source)
    page, view = window.page_images, window.page_images.view
    spot = view.viewport().rect().center() * 1.3
    before = view.mapToScene(spot)
    view.zoom_by(4, spot)
    after = view.mapToScene(spot)
    assert (after.x(), after.y()) == pytest.approx((before.x(), before.y()), abs=1)
    zoom, corner = view.zoom(), view.mapToScene(0, 0)
    page.imageList.setCurrentRow(1)
    assert view.zoom() == zoom and view.mapToScene(0, 0) == corner


# Alturas

def real_thicknesses(window):
    volume = window.page_volume
    return volume.manager.z_thicknesses * volume.scale_manager.z_step


def test_alturas_digitadas_chegam_ao_volume(window, source):
    open_folder(window, source)
    page = window.page_images
    type_heights(page, '12,7', '11.6')
    assert page.layer_panel.row() == 2                            # Enter passa para a próxima
    page.heightEdit.setText('abc')
    page.next_height()
    assert '02.png' not in page.heights and page.heightEdit.text() == ''
    assert window.heightsLabel.text() == '2 de 3 alturas'
    page.heightEdit.setText('11,5')
    window.show_area(main.VOLUME)                                 # Sem Enter e sem botão Salvar
    assert page.heights['02.png'] == '11,5'
    assert real_thicknesses(window) == pytest.approx([0.55, 0.6, 0.05])

    window.show_area(main.IMAGES)
    page.uniformSpinbox.setValue(0.3)
    page.uniformButton.click()
    assert list(page.heights.values()) == ['0', '0,3', '0,6']
    window.show_area(main.VOLUME)
    assert real_thicknesses(window) == pytest.approx([0.15, 0.3, 0.15])


def test_csv_ida_e_volta(window, source, tmp_path, monkeypatch):
    open_folder(window, source)
    page, path = window.page_images, tmp_path / 'alturas.csv'
    type_heights(page, '12,7', '', '11,5')
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *a: (str(path), ''))
    monkeypatch.setattr(QFileDialog, 'getOpenFileName', lambda *a: (str(path), ''))
    page.export_csv()
    page.fill_uniform()
    page.import_csv()
    assert page.heights == {'00.png': '12,7', '01.png': '1', '02.png': '11,5'}  # A sem altura não foi exportada


def test_volume_so_recarrega_o_que_mudou(window, source, monkeypatch):
    open_folder(window, source)
    calls = []
    volume, page = window.page_volume, window.page_images
    for name in ('reload_volume', 'receive_geometry_data'):
        run = getattr(volume, name)
        monkeypatch.setattr(volume, name, lambda *a, n=name, r=run: (calls.append(n), r(*a)))

    def visit():
        calls.clear()
        window.show_area(main.IMAGES)
        window.show_area(main.VOLUME)
        return calls

    assert visit() == ['reload_volume']
    assert visit() == []
    type_heights(page, '1', '5', '9')
    assert visit() == ['receive_geometry_data']
    page.run_invert()
    assert visit() == ['reload_volume']


def test_media_central_e_o_padrao_so_dos_projetos_novos(window, source, tmp_path):
    page = window.page_images
    assert page.combo_strategy.currentData() == 'centerAvg'
    open_folder(window, source)
    page.combo_strategy.setCurrentIndex(page.combo_strategy.findData('troughNext'))
    assert window.write_project(tmp_path / 'antigo.rec3d')
    open_folder(window, source)                                   # A mesma pasta mantém
    assert page.combo_strategy.currentData() == 'troughNext'
    other = tmp_path / 'outra'
    other.mkdir()
    cv2.imwrite(str(other / '00.png'), np.zeros((40, 50), np.uint8))
    open_folder(window, other)
    assert page.combo_strategy.currentData() == 'centerAvg'
    assert window.open_project(tmp_path / 'antigo.rec3d')         # O salvo volta com o modo que tinha
    assert page.combo_strategy.currentData() == 'troughNext'


def test_outra_pasta_nao_herda_alturas_nem_medidas(window, source, tmp_path):
    open_folder(window, source)
    page = window.page_images
    type_heights(page, '1', '2', '3')
    page.add_measurement(QPointF(0, 0), QPointF(50, 0))
    open_folder(window, source)                                   # A mesma pasta mantém
    assert len(page.heights) == 3 and page.measurements
    other = tmp_path / 'outra'
    other.mkdir()
    cv2.imwrite(str(other / '00.png'), np.zeros((40, 50), np.uint8))
    open_folder(window, other)
    assert not page.heights and not page.measurements
    empty = tmp_path / 'vazia'
    empty.mkdir()
    assert not page.open_folder(empty) and page.names() == ['00.png']  # O trabalho atual continua
    (other / '01.png').write_bytes(b'nada')
    open_folder(window, other)
    assert page.names() == ['00.png']                             # A foto danificada fica de fora


# Projeto, tela inicial e modo escuro

def test_abre_projeto_da_versao_anterior(window, source, tmp_path):
    """Estado gravado antes da área Imagens: alturas "0.0" omitidas e sem medidas."""
    open_folder(window, source)
    page = window.page_images
    old = {
        'import': {'source_dir': str(source), 'resample': 1.0, 'backup_resample': 1.0, 'blur': 5},
        'depth': {'values': {'01.png': '1,5', '02.png': '4.25'}, 'uniform': False, 'uniform_step': 7,
                  'direction': 'dec', 'strategy': 'centerAvg', 'factor': 10.0,
                  'layers': [[0, 8], [8, 21], [29, 14]]},
        'volume': window.page_volume.get_state(), 'camera': None, 'page': 1,
    }
    del old['volume']['exaggeration']
    old['volume']['scale'] = {'x': [0.5, 'μm'], 'y': [0.5, 'μm'], 'z': [0.1, 'μm']}
    path = tmp_path / 'antigo.rec3d'
    save_project(path, json.loads(json.dumps(old)), page.stack_dir, page.backup_dir, page.uncropped_dir, page.untreated_dir)
    assert window.open_project(path)
    assert page.heights == {'00.png': '0', '01.png': '1,5', '02.png': '4.25'}
    # O Fator Z era 10 px por μm. A escala da foto dá 2 px por μm: o exagero era de 5 vezes
    volume = window.page_volume
    assert page.unitCombo.currentData() == 'μm' and volume.scale_manager.exaggeration == 5
    assert real_thicknesses(window) == pytest.approx([0.75, 2.125, 1.375])
    assert volume.actors['Left'].GetBounds()[4:] == pytest.approx((0, 42.5), abs=0.1)
    assert not page.measurements and window.areas.currentIndex() == main.IMAGES


def test_projeto_guarda_medidas_e_alinhamento(window, source, tmp_path, monkeypatch):
    open_folder(window, source)
    page = window.page_images
    page.add_measurement(QPointF(300, 300), QPointF(400, 300))
    monkeypatch.setattr(images_area.AlignmentDialog, 'exec', lambda self: QDialog.Accepted)
    page.alignButton.click()
    lines, alignment = ends(page), page.alignment
    window.write_project(tmp_path / 'p.rec3d')
    page.reloadButton.click()
    page.remove_measurement(0)
    window.open_project(tmp_path / 'p.rec3d')
    assert ends(page) == pytest.approx(lines) and page.alignment == alignment


def test_tela_inicial_e_recentes(window, source, tmp_path):
    assert window.screens.currentIndex() == 0 and window.nav.isHidden()
    window.start_page.exampleButton.click()
    assert window.screens.currentIndex() == 1 and window.page_images.names()
    path = tmp_path / 'amostra ção.rec3d'
    window.write_project(path)
    window.show_start()
    button = window.start_page.recent.itemAt(0).widget()
    assert button.text().startswith('amostra ção\n') and not button.icon().isNull()
    window.imagesButton.click()                                   # Volta ao trabalho aberto
    assert window.screens.currentIndex() == 1
    path.unlink()
    window.open_recent(str(path.resolve()))
    assert not preferences.load()['recent']


def test_modo_escuro_e_lembrado_e_nao_muda_as_fotos(window, source, app):
    open_folder(window, source)
    window.show_area(main.VOLUME)
    before = window.image_files()
    window.toggle_theme()
    assert theme.current.dark and preferences.load()['dark']
    red = window.page_volume.plotter.background_color.float_rgb[0]
    assert red == pytest.approx(0x19 / 255, abs=0.01)
    assert window.image_files() == before
    assert main.preferences.load()['dark']
    window.toggle_theme()
    assert not theme.current.dark and not preferences.load()['dark']


def test_preferencias_danificadas_nao_impedem_a_abertura(app, tmp_path, monkeypatch):
    monkeypatch.setattr(Path, 'home', classmethod(lambda cls: tmp_path))
    file = tmp_path / 'Documents' / 'Rec3D' / 'preferences.json'
    file.parent.mkdir(parents=True)
    for text in ('{', '[]', '{"recent": [1, {"path": ""}]}'):
        file.write_text(text)
        assert preferences.load() == {'dark': False, 'language': None, 'recent': [], 'report': None}


def test_cabe_em_tela_pequena(window, source):
    """1366 x 768 menos a barra de tarefas e a de título do Windows."""
    open_folder(window, source)
    page = window.page_images
    for area in (main.IMAGES, main.VOLUME):
        window.show_area(area)
        for tool in ('select', 'measure', 'scale', 'crop'):
            page.set_tool(tool)
            QApplication.processEvents()
            size = window.minimumSizeHint()
            assert size.width() <= 1366 and size.height() <= 690
    for i in range(page.pages.count()):                           # Nada cortado na lateral do painel
        scroll = page.pages.widget(i)
        assert scroll.widget().minimumSizeHint().width() <= theme.px(312) - scroll.verticalScrollBar().sizeHint().width()


# Conferência do alinhamento e volume

def shown(view):
    """Tons mostrados no meio da foto."""
    image = view.viewport().grab().toImage()
    x, y = image.width() // 2, image.height() // 2
    return np.array([[image.pixelColor(x + i, y + j).lightness() for i in range(0, 40, 4)] for j in range(0, 40, 4)])


def test_sobrepor_a_imagem_anterior(window, source):
    for i, tone in enumerate((40, 100, 100)):
        cv2.imwrite(str(source / f'{i:02}.png'), np.full((300, 400), tone, np.uint8))
    open_folder(window, source)
    page, view = window.page_images, window.page_images.view
    page.imageList.setCurrentRow(1)
    assert shown(view) == pytest.approx(100, abs=1)
    page.overlayButton.click()
    assert not page.overlay_options.isHidden() and shown(view) == pytest.approx(70, abs=2)
    page.overlaySlider.setValue(0)
    assert shown(view) == pytest.approx(40, abs=2)                # Só a anterior
    page.overlaySlider.setValue(100)
    assert shown(view) == pytest.approx(100, abs=2)               # Só a atual
    page.overlayMode.setCurrentIndex(1)
    assert shown(view) == pytest.approx(60, abs=2)
    page.imageList.setCurrentRow(2)                               # Trocar de foto mantém a sobreposição
    assert shown(view) == pytest.approx(0, abs=1)
    page.run_invert()                                             # A foto mostrada é a do disco
    page.imageList.setCurrentRow(1)
    assert shown(view) == pytest.approx(60, abs=2)
    page.imageList.setCurrentRow(0)
    assert view.overlay.isVisible() is False and page.overlaySlider.isHidden()
    page.overlayButton.click()
    assert page.overlay_options.isHidden()


def test_converter_para_cinza_pelo_volume(window, source):
    open_folder(window, source)
    window.show_area(main.VOLUME)
    volume = window.page_volume
    assert not volume.btn_voxel_mode.isEnabled() and not volume.convertButton.isHidden()
    volume.convertButton.click()
    assert volume.btn_voxel_mode.isEnabled() and volume.convertButton.isHidden()


def test_unidade_das_alturas_da_a_proporcao_real(window, source):
    open_folder(window, source)
    page, volume = window.page_images, window.page_volume
    type_heights(page, '3', '2', '1')
    window.show_area(main.VOLUME)
    assert volume.real_geometry() is None
    volume.set_pixel_size(500, 'nm')
    page.unitCombo.setCurrentIndex(page.unitCombo.findData('μm'))
    window.show_area(main.VOLUME)
    dx, dy, sizes, unit = volume.real_geometry()
    assert (dx, dy) == pytest.approx((500, 500)) and unit == 'nm' and sizes == pytest.approx([500, 1000, 500])
    volume.realButton.click()
    assert volume.actors['Left'].GetBounds()[4:] == pytest.approx((0, 4))


# Recorte ajustável

def crop_to(page, x, y, w, h):
    page.set_tool('crop')
    page.view.set_crop(QRectF(x, y, w, h))
    page.cropApply.click()


def photo(page, folder=None, name='01.png'):
    return cv2.imread(str((folder or page.stack_dir) / name), cv2.IMREAD_UNCHANGED)


def test_medir_na_foto_com_dois_cliques(window, source):
    open_folder(window, source)
    page, view = window.page_images, window.page_images.view
    page.measureButton.click()
    a, b = (view.mapFromScene(QPointF(*p)) for p in ((200, 150), (600, 450)))
    QTest.mouseClick(view.viewport(), Qt.LeftButton, pos=a)
    assert not page.measurements
    QTest.keyClick(view, Qt.Key_Escape)                           # Desiste da primeira ponta
    QTest.mouseClick(view.viewport(), Qt.LeftButton, pos=a)
    QTest.mouseClick(view.viewport(), Qt.LeftButton, pos=b)
    assert ends(page) == pytest.approx(np.array([[(200, 150), (600, 450)]]), abs=3)
    drag(view, (200, 150), (600, 450))
    assert len(ends(page)) == 2


def test_ajustar_o_recorte_para_mais_e_para_menos(window, source):
    open_folder(window, source)
    page, view = window.page_images, window.page_images.view
    whole = photo(page)
    page.set_tool('measure')
    drag(view, (300, 200), (600, 450))
    line = ends(page)
    crop_to(page, 200, 100, 500, 400)
    np.testing.assert_array_equal(photo(page), whole[100:500, 200:700])
    assert ends(page) == pytest.approx(line - (200, 100))

    page.set_tool('crop')                                         # A foto inteira volta, com o recorte marcado
    assert (view.area().width(), view.area().height()) == whole.shape[1::-1]
    assert view.crop_box() == (200, 100, 500, 400)
    assert np.array([(p.x(), p.y()) for p in view.lines[0][:2]]) == pytest.approx(line[0])
    drag(view, (700, 500), (900, 600))                            # Puxa o canto para fora
    x, y, w, h = view.crop_box()
    assert (w, h) == pytest.approx((700, 500), abs=5)
    page.cropApply.click()
    np.testing.assert_array_equal(photo(page), whole[y:y + h, x:x + w])

    page.set_tool('crop')
    page.set_tool('select')                                       # Desistir não muda nada
    assert (view.area().width(), view.area().height()) == (w, h)
    page.uncropButton.click()
    np.testing.assert_array_equal(photo(page), whole)
    assert ends(page) == pytest.approx(line) and not page.uncropButton.isEnabled()
    assert not any(page.uncropped_dir.iterdir())


def test_desfazer_o_recorte_mantem_os_tratamentos(window, source):
    open_folder(window, source)
    page = window.page_images
    whole = photo(page)
    crop_to(page, 200, 100, 501, 401)
    page.run_grayscale()
    page.run_invert()
    gray = 255 - cv2.cvtColor(whole, cv2.COLOR_BGR2GRAY)
    np.testing.assert_array_equal(photo(page), gray[100:501, 200:701])
    page.downsample(0.5)
    assert page.crop[:2] == (100, 50) and photo(page).shape == page.crop[:1:-1]
    page.restoreBackup()                                          # A redução sai; o recorte e o cinza ficam
    np.testing.assert_array_equal(photo(page), gray[100:501, 200:701])
    assert page.crop == (200, 100, 501, 401) and page.resample == 1
    page.run_equalization()
    means = [photo(page, name=n).mean() for n in page.names()]
    assert np.ptp(means) < 1.5                                    # A conta vale para a parte recortada
    page.uncropButton.click()
    assert photo(page).shape == whole.shape[:2]                   # Continua em cinza


def test_alinhar_recortadas(window, source, monkeypatch):
    open_folder(window, source)
    page = window.page_images
    crop_to(page, 60, 50, 1000, 700)
    monkeypatch.setattr(images_area.AlignmentDialog, 'exec', lambda self: QDialog.Accepted)
    monkeypatch.setattr(images_area.AlignmentDialog, 'selected_crop', lambda self: (20, 10, 900, 600))
    page.run_alignment()
    assert page.crop == (80, 60, 900, 600)
    a, b = (cv2.cvtColor(photo(page, name=n), cv2.COLOR_BGR2GRAY)[200:400, 200:600].astype(float)
            for n in ('00.png', '01.png'))
    assert np.corrcoef(a.ravel(), b.ravel())[0, 1] > 0.9
    x, y, w, h = page.crop
    np.testing.assert_array_equal(photo(page), photo(page, page.uncropped_dir)[y:y + h, x:x + w])


def test_projeto_guarda_o_que_foi_cortado(window, source, tmp_path):
    open_folder(window, source)
    page = window.page_images
    whole = photo(page)
    crop_to(page, 200, 100, 500, 400)
    page.run_invert()
    path = tmp_path / 'recortado.rec3d'
    assert window.write_project(path)
    page.uncropButton.click()
    assert window.signature() != window.saved_signature
    window.saved_signature = window.signature()
    assert window.open_project(path)
    assert page.crop == (200, 100, 500, 400) and photo(page).shape[:2] == (400, 500)
    page.uncropButton.click()
    np.testing.assert_array_equal(photo(page), 255 - whole)
    page.set_tool('crop')
    page.select_whole()
    page.cropApply.click()                                        # Foto inteira, sem recorte: nada a fazer
    assert page.crop is None


# Barra de escala

def test_arrastar_a_barra_de_escala(window, source):
    open_folder(window, source)
    page, view = window.page_images, window.page_images.view
    page.scaleButton.click()
    view.set_bar([QPointF(300, 300), QPointF(500, 300)])

    def bar():
        return np.array([(p.x(), p.y()) for p in view.bar])

    drag(view, (500, 300), (600, 302))                            # Uma ponta; quase na horizontal, ela encaixa
    assert bar() == pytest.approx(np.array([(300, 300), (600, 300)]), abs=3) and bar()[0, 1] == bar()[1, 1]
    drag(view, (300, 300), (350, 400))                            # A outra, em qualquer direção
    assert bar() == pytest.approx(np.array([(350, 400), (600, 300)]), abs=3)
    view.set_bar([QPointF(300, 300), QPointF(500, 300)])
    drag(view, (400, 300), (450, 360))                            # A linha leva as duas
    assert bar() == pytest.approx(np.array([(350, 360), (550, 360)]), abs=3)
    drag(view, (450, 360), (5, 360))                              # Para na borda, com o mesmo comprimento
    assert bar()[0, 0] == 0 and bar()[1, 0] == pytest.approx(200)
    before = bar()
    QTest.mouseClick(view.viewport(), Qt.LeftButton, pos=view.mapFromScene(QPointF(100, 360)))
    assert (bar() == before).all()                                # Clicar na barra não recomeça a marcação
    QTest.mouseClick(view.viewport(), Qt.LeftButton, pos=view.mapFromScene(QPointF(700, 200)))
    assert len(view.bar) == 1                                     # Clicar longe dela, sim
    page.barValue.setValue(50)
    assert not page.scaleApply.isEnabled()


def test_arrastar_a_barra_em_outra_foto(window, source):
    open_folder(window, source)
    dialog = images_area.ScaleDialog(window.page_images.stack_dir)
    dialog.show()
    QApplication.processEvents()
    dialog.valueSpin.setValue(50)
    assert dialog.bar_length() == 100
    (a, b), text = dialog.view.bar, dialog.resultLabel.text()
    drag(dialog.view, (b.x(), b.y()), (b.x() + 25, b.y()))
    assert dialog.bar_length() == pytest.approx(125, abs=2) and dialog.resultLabel.text() != text
    dialog.done(QDialog.Rejected)
