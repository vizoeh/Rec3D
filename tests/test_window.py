"""Alinhamento, escala e projeto na janela principal, em uma pasta de usuário temporária."""
import os
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

if sys.platform.startswith('linux') and not os.environ.get('DISPLAY'):
    pytest.skip('sem tela disponível', allow_module_level=True)

from PySide6.QtCore import QPointF
from PySide6.QtGui import QFontDatabase, QIcon
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

import images_area
import main
import theme
from startup import startup
from test_alignment import MOVES, draw_label, photograph, sample


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication(['rec3d'])


@pytest.fixture
def source(tmp_path):
    folder = tmp_path / 'fotos'
    folder.mkdir()
    for i, move in enumerate(MOVES[:3]):
        photo, _ = photograph(sample(), move)
        draw_label(photo)
        color = cv2.merge([photo // 2, photo, photo])
        color[690:735, 860:980] = photo[690:735, 860:980, None]  # A etiqueta é branca
        cv2.imwrite(str(folder / f'{i:02}.png'), color)
    return folder


@pytest.fixture
def window(app, tmp_path, monkeypatch):
    monkeypatch.setattr(Path, 'home', classmethod(lambda cls: tmp_path))
    for kind in ('information', 'warning', 'critical'):
        monkeypatch.setattr(QMessageBox, kind, lambda *args: None)
    startup()
    w = main.MainWindow()
    w.show()
    app.processEvents()
    yield w
    w.page_volume.plotter.close()
    w.saved_signature = w.signature()  # Fecha sem perguntar
    w.close()
    CLOSED.append(w)


# O VTK pode travar quando o Python apaga uma janela 3D já fechada. No programa isso não
# acontece, porque só existe uma; aqui, guardar as janelas evita que sejam apagadas.
CLOSED = []


def open_folder(window, folder):
    assert window.page_images.open_folder(folder)


def current_images(window):
    return {f.name: cv2.imread(str(f), cv2.IMREAD_UNCHANGED)
            for f in window.page_images.stack_dir.iterdir()}


def test_alinhar_pela_interface(window, source, monkeypatch):
    open_folder(window, source)
    before = current_images(window)
    monkeypatch.setattr(images_area.AlignmentDialog, 'exec', lambda self: QDialog.Rejected)
    window.page_images.alignButton.click()
    assert all(np.array_equal(before[n], img) for n, img in current_images(window).items())

    monkeypatch.setattr(images_area.AlignmentDialog, 'exec', lambda self: QDialog.Accepted)
    window.page_images.alignButton.click()
    sizes = {img.shape for img in current_images(window).values()}
    assert len(sizes) == 1 and sizes != {before['00.png'].shape}


def test_escala_acompanha_o_tamanho_das_imagens(window, source):
    open_folder(window, source)

    volume, page = window.page_volume, window.page_images
    page.scaleButton.click()
    assert [p.x() for p in page.view.bar] == [870, 970]  # Localizada sozinha
    assert not page.scaleApply.isEnabled()
    page.barValue.setValue(50)
    page.scaleApply.click()
    assert page.pixel == (0.5, 0.5, 'μm')
    assert volume.scale_manager.scale_x == volume.scale_manager.scale_y == 0.5
    assert volume.scale_manager.unit_x == 'μm'

    page.downsample(0.5)
    page.downsample(0.5)
    assert volume.scale_manager.scale_x == pytest.approx(2)
    page.restoreBackup()
    assert volume.scale_manager.scale_x == pytest.approx(0.5)
    page.downsample(0.25)
    page.reloadButton.click()  # Original
    assert volume.scale_manager.scale_x == pytest.approx(0.5)


def test_foto_externa_desconta_o_downsampling(window, source):
    open_folder(window, source)
    window.page_images.downsample(0.5)
    dialog = images_area.ScaleDialog(window.page_images.stack_dir, window.page_images.resample)
    dialog.load_image(source / '00.png', True)
    dialog.set_points([QPointF(0, 0), QPointF(30, 40)])
    dialog.valueSpin.setValue(25)
    assert dialog.result_scale() == (1.0, 'μm')


def type_heights(page, *texts):
    page.imageList.setCurrentRow(0)
    for text in texts:
        page.heightEdit.setText(text)
        page.next_height()


def fill_work(window, source):
    """Muda tudo o que o projeto precisa guardar."""
    open_folder(window, source)
    page, volume = window.page_images, window.page_volume
    page.downsample(0.5)
    page.run_grayscale()
    type_heights(page, '0.0', '1,5', '4.25')
    page.combo_strategy.setCurrentIndex(2)     # Diferente do padrão
    page.unitCombo.setCurrentIndex(page.unitCombo.findData('μm'))
    page.add_measurement(QPointF(10, 20), QPointF(110, 20))
    window.show_area(main.VOLUME)
    volume.set_pixel_size(1.17, 'μm')
    volume.set_exaggeration(30)
    volume.sliders['x'].setValue((10, 80))
    volume.interpolCombo.setCurrentIndex(2)
    volume.threshold_spin.setValue(99)
    volume.btn_voxel_mode.click()
    volume.plotter.camera_position = [(900, 800, 700), (100, 90, 20), (0, 0, 1)]


def test_projeto_volta_igual(window, source, tmp_path):
    fill_work(window, source)
    state, images = window.get_state(), current_images(window)
    layers, camera = window.page_volume.memory, window.page_volume.get_camera()
    path = tmp_path / 'amostra.rec3d'
    assert window.write_project(path)
    assert window.confirm_discard()

    # Outro trabalho, com os mesmos nomes de arquivo e outros valores
    open_folder(window, source)
    assert window.project_path is None
    type_heights(window.page_images, '77')
    window.page_images.unitCombo.setCurrentIndex(0)
    window.show_area(main.VOLUME)
    window.page_volume.set_pixel_size(9, 'mm')
    window.page_volume.set_exaggeration(None)

    assert window.open_project(path)
    assert window.get_state() == state
    loaded = current_images(window)
    assert loaded.keys() == images.keys()
    assert all(np.array_equal(loaded[n], images[n]) for n in images)
    volume = window.page_volume
    assert [tuple(map(int, l)) for l in volume.memory] == [tuple(map(int, l)) for l in layers]
    assert np.allclose(volume.get_camera(), camera)
    assert volume.voxel_actor is not None and volume.voxel_threshold == 99
    assert volume.manager.interpolation_mode == 'cubic'
    assert window.areas.currentIndex() == main.VOLUME
    # O backup também voltou
    window.page_images.restoreBackup()
    assert current_images(window)['00.png'].shape[:2] == (750, 1000)


def test_pergunta_antes_de_perder_o_trabalho(window, source, tmp_path, monkeypatch):
    asked = []

    def answer(button):
        monkeypatch.setattr(QMessageBox, 'question', lambda *args: asked.append(1) or button)

    answer(QMessageBox.Cancel)
    assert window.confirm_discard() and not asked  # Nada importado
    open_folder(window, source)
    assert not window.close() and asked            # Cancelar mantém a janela aberta
    window.write_project(tmp_path / 'p.rec3d')
    asked.clear()
    window.show_area(main.VOLUME)                  # Só olhar não é mudança
    window.show_area(main.IMAGES)
    assert window.confirm_discard() and not asked
    window.page_images.run_invert()
    answer(QMessageBox.Discard)
    assert window.confirm_discard() and asked


def test_projeto_danificado_mantem_o_trabalho(window, source, tmp_path):
    open_folder(window, source)
    before = current_images(window)
    bad = tmp_path / 'ruim.rec3d'
    bad.write_bytes(b'nada')
    assert not window.open_project(bad)
    assert current_images(window).keys() == before.keys()
    assert window.project_path is None


def test_primeira_abertura_enquadra_o_volume(window, source):
    open_folder(window, source)
    volume = window.page_volume
    volume.reload_volume()
    distance = np.linalg.norm(np.subtract(*volume.get_camera()[:2]))
    assert distance > 1000
    volume.plotter.camera_position = [(900, 800, 700), (100, 90, 20), (0, 0, 1)]
    camera = volume.get_camera()
    volume.reload_volume()  # Atualizar não mexe na câmera
    assert np.allclose(volume.get_camera(), camera)


def test_escala_de_cinza_sobrevive_a_tudo_ate_o_modo_voxel(window, source, monkeypatch):
    monkeypatch.setattr(images_area.AlignmentDialog, 'exec', lambda self: QDialog.Accepted)
    page, volume = window.page_images, window.page_volume

    def is_gray():
        volume.reload_volume()
        return volume.manager.is_grayscale and volume.btn_voxel_mode.isEnabled()

    open_folder(window, source)
    page.run_grayscale()
    page.imageList.setCurrentRow(0)
    for step in (page.run_equalization, page.run_blur, page.run_invert,
                 page.alignButton.click, lambda: page.downsample(0.5), page.restoreBackup):
        step()
        assert is_gray()

    # Convertido depois do downsampling: o backup ainda era colorido
    page.reloadButton.click()
    assert not is_gray()
    page.downsample(0.5)
    page.run_grayscale()
    page.restoreBackup()
    assert is_gray()


def test_identity_follows_theme(window):
    """O símbolo existe nos dois modos e muda com o tema; a letra do programa foi carregada."""
    assert 'Schibsted Grotesk' in QFontDatabase.families()
    before = window.logo.pixmap().toImage(), window.start_page.logo.pixmap().toImage()
    window.toggle_theme()
    after = window.logo.pixmap().toImage(), window.start_page.logo.pixmap().toImage()
    window.toggle_theme()
    for old, new in zip(before, after):
        assert not old.isNull() and not new.isNull() and old != new


def test_icon_has_windows_sizes(app):
    sizes = {size.width() for size in QIcon(str(theme.ASSETS.parent / 'icon.ico')).availableSizes()}
    assert {16, 24, 32, 48, 256} <= sizes


def test_recortar_enquadra_o_volume_de_novo(window, source):
    open_folder(window, source)
    window.show_area(main.VOLUME)
    volume = window.page_volume
    volume.measurement_tool.points = [np.zeros(3), np.ones(3)]
    window.page_images.change_crop((600, 400, 300, 200))
    window.update_volume()
    assert not volume.measurement_tool.points                     # Os pontos eram da foto inteira
    x, y, _ = volume.plotter.camera.focal_point
    assert (x, y) == pytest.approx((150, 100), abs=1)
    window.page_images.undo_crop()
    window.update_volume()
    x, y, _ = volume.plotter.camera.focal_point
    assert x > 300 and y > 200
