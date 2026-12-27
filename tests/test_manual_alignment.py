"""Ajuste do alinhamento à mão e correção de ampliação, com a janela real."""
import cv2
import numpy as np
import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog

import alignment as al
import images_area
from alignment_dialog import POINTS, STAY, AlignmentDialog, ManualAlignmentDialog
from test_alignment import HEIGHT, MOVES, WIDTH, corner_error, photograph, sample, stack  # noqa: F401
from test_images_area import crop_to, drag, ends, photo
from test_window import app, open_folder, source, window  # noqa: F401

SIZE = (WIDTH, HEIGHT)
# O que leva cada foto de volta à posição da primeira
TRUTH = [photograph(sample(), move)[1] for move in MOVES[:3]]


@pytest.fixture
def manual(app, stack):  # noqa: F811
    files = al.list_images(stack[0])
    dialog = ManualAlignmentDialog(files, [STAY] * len(files), 1, True, SIZE)
    dialog.show()
    app.processEvents()
    yield dialog
    dialog.done(QDialog.Rejected)


def click(dialog, point):
    view = dialog.view
    QTest.mouseClick(view.viewport(), Qt.LeftButton, pos=view.mapFromScene(QPointF(*(np.array(point) + 0.5))))


def test_arrastar_teclado_e_numeros(manual):
    step = 1 / manual.view.transform().m11()        # px da foto por px da tela
    drag(manual.view, (400, 300), (440, 280))
    dx, dy, angle, zoom = al.movement_of(manual.matrix, SIZE)
    assert (dx, dy) == pytest.approx((40, -20), abs=2 * step) and (angle, zoom) == pytest.approx((0, 1))
    QTest.keyClick(manual.view, Qt.Key_Left)
    QTest.keyClick(manual.view, Qt.Key_Down, Qt.ShiftModifier)
    assert al.movement_of(manual.matrix, SIZE)[:2] == pytest.approx((dx - 1, dy + 10))
    manual.fields[2].setValue(3)
    assert al.movement_of(manual.matrix, SIZE) == pytest.approx((dx - 1, dy + 10, 3, 1))
    manual.resetButton.click()
    np.testing.assert_allclose(manual.matrix, STAY)


def test_pontos_iguais_encaixam_a_foto(manual):
    manual.pointsButton.click()
    assert manual.view.tool == POINTS
    step = 1 / manual.view.transform().m11()
    for detail in ((250, 200), (750, 250), (450, 600)):
        click(manual, al._apply(TRUTH[0], np.array(detail, float)))
        # O mesmo detalhe, onde ele aparece agora na foto que se move
        there = al._apply(al._invert(TRUTH[1]), np.array(detail, float))
        click(manual, al._apply(manual.matrix, there))
    assert len(manual.pairs) == 3 and corner_error(manual.matrix, TRUTH[1]) < 6 * step
    manual.moveButton.click()
    manual.fit()        # O programa termina o encaixe
    assert corner_error(manual.matrix, TRUTH[1]) < 1


def test_sem_ampliacao_e_fotos_seguintes(manual):
    manual.fields[3].setValue(102)
    assert al.movement_of(manual.matrix, SIZE)[3] == pytest.approx(1.02)
    manual.zoomCheck.setChecked(False)
    assert al.movement_of(manual.matrix, SIZE)[3] == pytest.approx(1) and not manual.fields[3].isEnabled()
    manual.shift(10, 5)
    assert list(manual.result_matrices()) == [1]
    manual.followCheck.setChecked(True)
    result = manual.result_matrices()
    assert list(result) == [1, 2, 3, 4]
    np.testing.assert_allclose(result[4], manual.matrix)


def test_conferencia_mostra_o_que_muda_sem_a_correcao(app, stack, monkeypatch):  # noqa: F811
    dialog = AlignmentDialog(al.compute_alignment(stack[0]))
    assert '02.png' in dialog.zoomNote.text() and '98,5 px' in dialog.zoomNote.text()
    dialog.zoomCheck.setChecked(False)
    assert '9 px' in dialog.zoomNote.text() and 'não corrigida' in dialog.table.item(2, 4).text()
    assert dialog.alignment.movement(2)[3] == pytest.approx(1)

    def adjust(self):
        self.shift(7, 0)
        return QDialog.Accepted
    monkeypatch.setattr(ManualAlignmentDialog, 'exec', adjust)
    dialog.previewSlider.setValue(3)
    before = dialog.alignment.movement(3)[0]
    dialog.adjustButton.click()
    assert dialog.alignment.movement(3)[0] == pytest.approx(before + 7) and dialog.status(3) == "Ajustada à mão"
    dialog.zoomCheck.setChecked(True)       # O ajuste à mão não se perde
    assert dialog.alignment.movement(3)[0] == pytest.approx(before + 7)
    dialog.done(QDialog.Rejected)


def test_ajuste_a_mao_na_area_imagens(window, source, tmp_path, monkeypatch):  # noqa: F811
    open_folder(window, source)
    page = window.page_images
    page.run_grayscale()
    crop_to(page, 100, 80, 700, 500)
    page.imageList.setCurrentRow(1)
    page.add_measurement(QPointF(300, 300), QPointF(400, 300))
    before, others = ends(page), [photo(page, name=n) for n in ('00.png', '02.png')]

    def adjust(self):
        self.shift(12, -9)
        self.cropCheck.setChecked(False)
        return QDialog.Accepted
    monkeypatch.setattr(images_area.ManualAlignmentDialog, 'exec', adjust)
    old = photo(page)
    page.adjustButton.click()
    assert page.crop == (100, 80, 700, 500)
    # O que entrou pela borda veio da foto inteira, sem faixa preta
    np.testing.assert_array_equal(photo(page)[:400, 12:], old[9:409, :-12])
    assert (photo(page)[:, :12] > 0).mean() > .95
    assert ends(page) == pytest.approx(before + (12, -9))
    for name, image in zip(('00.png', '02.png'), others):
        np.testing.assert_array_equal(photo(page, name=name), image)
    assert list(page.alignment) == ['01.png'] and page.alignment['01.png']['status'] == "Ajustada à mão"
    page.adjustButton.click()
    assert page.alignment['01.png']['dx'] == pytest.approx(24)      # Soma os dois ajustes

    window.history.undo()
    assert page.alignment['01.png']['dx'] == pytest.approx(12)


def test_escolha_da_ampliacao_fica_no_projeto(window, source, tmp_path, monkeypatch):  # noqa: F811
    open_folder(window, source)
    page = window.page_images

    def accept(self):
        self.zoomCheck.setChecked(False)
        return QDialog.Accepted
    monkeypatch.setattr(images_area.AlignmentDialog, 'exec', accept)
    page.run_alignment()
    info = page.alignment['02.png']
    assert info['zoom'] == pytest.approx(1) and info['measured_zoom'] == pytest.approx(1 / 1.015, abs=.001)
    page.imageList.setCurrentRow(2)
    assert 'não corrigida' in page.alignFields[3].text()
    window.write_project(tmp_path / 'p.rec3d')
    page.correct_zoom = True
    window.open_project(tmp_path / 'p.rec3d')
    assert page.correct_zoom is False


def test_recorte_so_diminui_onde_falta_foto(window, source):  # noqa: F811
    open_folder(window, source)
    page = window.page_images
    crop_to(page, 100, 80, 700, 500)
    files = page.files()

    def part(dx):
        move = al.matrix_of((dx, 0, 0, 1), (700, 500))
        return page.common_part(al.Alignment(files, (700, 500), 0, [STAY, move, STAY], [0] * 3, [0.0] * 3))
    assert part(50) == (0, 0, 700, 500)
    x, y, w, h = part(150)
    assert 50 <= x <= 56 and x + w == 700 and (y, h) == (0, 500)
