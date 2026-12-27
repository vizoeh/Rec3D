"""Tratamentos como lista de etapas: os filtros, com imagens de resposta conhecida, e a lista na janela real."""
import json
import os
import sys

import cv2
import numpy as np
import pytest

import photos
import treatments as t
from treatments import Recipe, apply_recipe, new_step

rng = np.random.default_rng(0)


@pytest.fixture(scope='module')
def scene():
    """(foto sem defeitos, máscara dos poros). Material em 170, poros em 35, com ruído."""
    pores = np.zeros((500, 700), np.uint8)
    for _ in range(30):
        centre = tuple(int(v) for v in rng.uniform((30, 30), (670, 470)))
        cv2.ellipse(pores, centre, tuple(int(v) for v in rng.integers(5, 16, 2)), rng.uniform(0, 180), 0, 360, 1, -1)
    photo = np.where(pores > 0, 35., 170.) + rng.normal(0, 4, pores.shape)
    return photo, pores > 0


def to8(image):
    return np.clip(np.round(image), 0, 255).astype(np.uint8)


# Filtros

@pytest.mark.parametrize('degree', [2, 4])
def test_iluminacao_volta_a_ser_uniforme_sem_mexer_nos_poros(scene, degree):
    photo, pores = scene
    y, x = np.mgrid[-1:1:500j, -1:1:700j]
    shaded = to8(photo * (1 - .25 * (x ** 2 + y ** 2) + .1 * x))
    fixed = t.fix_illumination(shaded, degree)
    assert (shaded < 100).sum() > 1.5 * pores.sum()             # A sombra parecia poro
    assert (fixed < 100).sum() == pytest.approx(pores.sum(), rel=.005)
    assert fixed[~pores].std() < 6 < 15 < shaded[~pores].std()


def test_iluminacao_ignora_a_resina_e_nao_falha_sem_dados(scene):
    photo, pores = scene
    photo = photo.copy()
    photo[:, 500:] = 40                                         # Resina em mais de um quarto da foto
    fixed = t.fix_illumination(to8(photo))
    assert np.abs(fixed[:, :480].astype(float) - to8(photo)[:, :480]).mean() < 2
    for flat in (0, 255):
        image = np.full((60, 80), flat, np.uint8)
        np.testing.assert_array_equal(t.fix_illumination(image), image)


def test_riscos_saem_e_poros_ficam(scene):
    photo, pores = scene
    scratches = np.zeros(pores.shape, np.uint8)
    for a, b in (((20, 40), (680, 200)), ((100, 480), (400, 10)), ((300, 300), (690, 310))):
        cv2.line(scratches, a, b, 1, 2)
    only = (scratches > 0) & ~pores
    image = photo.copy()
    image[only] = 110
    image = to8(image)
    cleaned = t.remove_scratches(image)
    assert (image[only] < 140).mean() > .95 and (cleaned[only] < 140).mean() < .1
    assert (cleaned[pores] < 100).mean() > .995


def test_pontos_soltos_pela_area_e_o_resto_intacto(scene):
    photo, pores = scene
    image, spots = photo.copy(), np.zeros(pores.shape, bool)
    free = cv2.dilate(pores.astype(np.uint8), np.ones((9, 9))) == 0
    for y, x in ((50, 50), (100, 333), (250, 610), (444, 200), (400, 400)):
        spots[y:y + 3, x:x + 3] = True
    spots &= free
    image[spots] = 60
    image = to8(image)
    cleaned = t.remove_specks(image, area=20)
    assert spots.sum() >= 27 and not (cleaned[spots] < 100).any()
    np.testing.assert_array_equal(cleaned[pores], image[pores])
    assert (t.remove_specks(image, area=5)[spots] < 100).all()  # Maiores que o pedido: ficam
    inverted = 255 - t.remove_specks(255 - image, area=20, tone='light')
    np.testing.assert_array_equal(inverted, cleaned)


def test_a_etiqueta_da_escala_fica_inteira(scene):
    from scale_bar import find_scale_bar
    image = to8(scene[0])
    cv2.rectangle(image, (560, 455), (679, 490), 255, -1)
    cv2.putText(image, '100 um', (575, 474), cv2.FONT_HERSHEY_SIMPLEX, .6, 0, 2)
    image[482:486, 570:670] = 0
    bar = find_scale_bar(image)
    assert bar
    for clean in (t.remove_scratches, t.remove_specks):
        np.testing.assert_array_equal(clean(image, tone='both')[455:491, 560:680], image[455:491, 560:680])
        assert find_scale_bar(clean(image)) == bar


def test_foto_colorida_mantem_a_cor(scene):
    gray = to8(scene[0])
    color = cv2.merge([gray // 2, gray, gray])
    for kind, run in t.FILTERS.items():
        result = run(color)
        assert result.shape == color.shape and result.dtype == np.uint8, kind
        b, g, r = (float(result[..., c][~scene[1]].mean()) for c in range(3))
        assert b < .8 * g and abs(g - r) < 10, kind


# Lista

@pytest.fixture
def folder(tmp_path):
    base, target = tmp_path / 'base', tmp_path / 'pronta'
    base.mkdir(), target.mkdir()
    for i in range(4):
        image = np.clip(rng.normal(90 + 25 * i, 12 + 3 * i, (80, 100)), 0, 255).astype(np.uint8)
        photos.write(base / f'{i:02}.png', image)
        photos.write(target / f'{i:02}.png', image)
    photos.flush()
    return base, target


def result(target):
    photos.flush()
    return {f.name: photos.read(f) for f in photos.list_photos(target)}


def test_so_refaz_o_que_mudou_e_da_o_mesmo_que_refazer_tudo(folder, tmp_path):
    base, target = folder
    fresh = tmp_path / 'do zero'
    fresh.mkdir()
    lists = [[], [new_step('blur')], [new_step('blur'), new_step('equalize', reference='02.png')]]
    lists.append([*lists[-1], new_step('levels', '01.png', contrast=150)])
    lists.append([{**lists[-1][0], 'off': ['02.png']}, *lists[-1][1:]])     # A referência muda: todas mudam
    lists.append([*lists[-1], new_step('invert', '03.png')])
    lists.append([lists[-1][-1], *lists[-1][:-1]])
    lists.append([{**lists[-1][0], 'on': False}, *lists[-1][1:]])
    changed, before = [], Recipe([], base)
    for steps in lists[1:]:
        recipe = Recipe(steps, base)
        changed.append(sorted(int(n[:2]) for n in apply_recipe(recipe, target, before)))
        apply_recipe(recipe, fresh)
        a, b = result(target), result(fresh)
        assert a.keys() == b.keys() and all(np.array_equal(a[n], b[n]) for n in a)
        before = recipe
    assert changed == [[0, 1, 2, 3], [0, 1, 3], [1], [0, 1, 2, 3], [3], [3], [3]]


def test_foto_de_referencia_que_sai_continua_valendo(folder):
    base, target = folder
    steps = [new_step('blur'), new_step('equalize', reference='02.png')]
    apply_recipe(Recipe(steps, base), target)
    before = result(target)
    frozen = json.loads(json.dumps(t.freeze_reference(steps, '02.png', Recipe(steps, base))))
    photos.flush()
    (base / '02.png').unlink(), (target / '02.png').unlink()
    apply_recipe(Recipe(frozen, base), target)
    after = result(target)
    assert all(np.array_equal(after[n], before[n]) for n in after) and len(after) == 3


def test_16_bits(tmp_path):
    base, target = tmp_path / 'a', tmp_path / 'b'
    base.mkdir(), target.mkdir()
    image = rng.integers(0, 4096, (50, 60)).astype(np.uint16)
    photos.write(base / '0.tif', image)
    photos.write(base / '1.tif', image // 2)
    photos.flush()
    apply_recipe(Recipe([new_step('invert')], base), target)
    np.testing.assert_array_equal(result(target)['0.tif'], 4095 - image)
    apply_recipe(Recipe([new_step('levels', '0.tif')], base), target)       # Uma só em 8 bits quebraria o volume
    assert {i.dtype for i in result(target).values()} == {np.dtype(np.uint8)}
    np.testing.assert_array_equal(result(target)['1.tif'], (image // 2) >> 4)


def test_fora_da_foto_alinhada_continua_preto(folder):
    base, target = folder
    edges = {'01.png': [[[10, 0], [100, 0], [100, 80], [10, 80]]]}
    apply_recipe(Recipe([new_step('invert')], base, edges=edges), target)
    image = result(target)['01.png']
    assert not image[:, :9].any() and image[:, 12:].any(axis=0).all()
    assert result(target)['00.png'][:, :9].any()


def test_reducao_ajusta_os_tamanhos():
    steps = [new_step('blur', size=9), new_step('blur', size=3), new_step('specks', area=20), new_step('scratches')]
    half = t.scaled(steps, .5)
    assert [s['params'].get('size') for s in half[:2]] == [5, 3]
    assert half[2]['params']['area'] == 5
    assert (half[3]['params']['width'], half[3]['params']['length'], half[3]['params']['contrast']) == (2, 30, 20)
    assert steps[0]['params']['size'] == 9


# Na janela

if sys.platform.startswith('linux') and not os.environ.get('DISPLAY'):
    pytest.skip('sem tela disponível', allow_module_level=True)

from PySide6.QtWidgets import QDialog, QMessageBox  # noqa: E402

import images_area  # noqa: E402
from test_window import app, open_folder, source, window  # noqa: E402, F401
from treatment_dialog import TreatmentDialog  # noqa: E402


@pytest.fixture
def page(window, source):  # noqa: F811
    open_folder(window, source)
    window.page_images.run_grayscale()
    return window.page_images


def shown(page):
    return result(page.stack_dir)


def equal(a, b):
    return a.keys() == b.keys() and all(np.array_equal(a[n], b[n]) for n in a)


def test_desligar_ajustar_e_apagar_nao_deixam_sobra(page):
    clean = shown(page)
    page.add_step('blur', size=5)
    blurred = shown(page)
    page.add_step('invert')
    row = page.stepBox.rows[1]
    row.check.click()
    assert equal(shown(page), blurred) and not page.steps[1]['on']
    page.stepBox.rows[1].check.click()
    page.move_step(1, 0)
    assert [s['kind'] for s in page.steps] == ['invert', 'blur']
    page.remove_step(0)
    assert equal(shown(page), blurred)
    page.remove_step(0)
    assert equal(shown(page), clean) and not any(page.untreated_dir.iterdir()) and not page.stepBox.rows


def test_tratamento_so_em_uma_foto_avisa(page):
    clean = shown(page)
    page.add_step('invert')
    page.imageList.setCurrentRow(1)
    page.photoStepBox.rows[0].check.click()
    now = shown(page)
    assert np.array_equal(now['01.png'], clean['01.png']) and not np.array_equal(now['00.png'], clean['00.png'])
    assert '01' in page.stepNote.text() and not page.stepNote.isHidden() and not page.photoStepNote.isHidden()
    assert 'Tratamento' in page.imageList.item(1).toolTip() and 'Tratamento' not in page.imageList.item(0).toolTip()
    page.imageList.setCurrentRow(0)
    assert page.photoStepNote.isHidden()
    page.imageList.setCurrentRow(1)
    page.photoStepBox.rows[0].check.click()
    assert page.stepNote.isHidden() and not page.steps[0]['off']


def test_ajustar_so_aqui(page, monkeypatch):
    page.add_step('blur', size=3)
    page.imageList.setCurrentRow(2)
    before = shown(page)

    def choose(dialog):
        dialog.fields['size'].setValue(9)
        return QDialog.Accepted
    monkeypatch.setattr(TreatmentDialog, 'exec', choose)
    page.photoStepBox.rows[0].button.click()
    after = shown(page)
    assert [n for n in after if not np.array_equal(after[n], before[n])] == ['02.png']
    np.testing.assert_array_equal(after['02.png'], cv2.medianBlur(photos.read(page.untreated_dir / '02.png'), 9))
    assert [(s['photo'], s['params']['size'], s['off']) for s in page.steps] == [(None, 3, ['02.png']), ('02.png', 9, [])]


def test_previa_mostra_o_que_sera_aplicado(app, page, monkeypatch):  # noqa: F811
    from PySide6.QtTest import QTest
    page.add_step('blur')
    page.change_crop((100, 80, 500, 400))
    dialog = TreatmentDialog(page, new_step('levels', contrast=200), 1, choose_photo=True)
    for _ in range(100):
        QTest.qWait(50)
        if dialog.images:
            break
    np.testing.assert_array_equal(dialog.images[0], shown(page)['00.png'])
    assert '128' in dialog.effectLabel.text() and '%' in dialog.effectLabel.text()
    page.change_steps([*page.steps, dialog.step()])
    np.testing.assert_array_equal(dialog.images[1], shown(page)['00.png'])
    dialog.done(0)


def test_apagar_pergunta(page, monkeypatch):
    page.add_step('invert')
    monkeypatch.setattr(QMessageBox, 'question', lambda *a: QMessageBox.Cancel)
    page.stepBox.rows[0].trash.click()
    assert len(page.steps) == 1
    monkeypatch.setattr(QMessageBox, 'question', lambda *a: QMessageBox.Yes)
    page.stepBox.rows[0].trash.click()
    assert not page.steps


def test_projeto_guarda_as_etapas(window, page, tmp_path):  # noqa: F811
    page.add_step('blur', size=5)
    page.add_step('equalize', reference='01.png')
    page.change_crop((100, 80, 500, 400))
    page.downsample(.5)
    page.switch_step(1, False, only='02.png')
    before, state = shown(page), page.get_state()
    path = tmp_path / 'p.rec3d'
    assert window.write_project(path)
    page.reload_originals()
    assert not page.steps
    window.saved_signature = window.signature()
    assert window.open_project(path)
    assert equal(shown(page), before) and page.get_state() == state
    page.restoreBackup()
    assert [s['params'].get('size') for s in page.steps] == [5, None] and page.crop == (100, 80, 500, 400)
    page.remove_step(1), page.remove_step(0)
    page.undo_crop()
    assert shown(page)['00.png'].shape == cv2.imread(str(page.selected_dir + '/00.png')).shape[:2]


def test_alinhar_sem_recorte_e_inverter(page, monkeypatch):
    monkeypatch.setattr(images_area.AlignmentDialog, 'exec', lambda self: QDialog.Accepted)
    monkeypatch.setattr(images_area.AlignmentDialog, 'selected_crop', lambda self: None)
    page.add_step('blur')
    page.run_alignment()
    empty = (photos.read(page.untreated_dir / '01.png') == 0).astype(np.uint8)
    empty = cv2.erode(empty, np.ones((9, 9)), borderValue=1) > 0    # Sem o texto preto da etiqueta
    assert empty.mean() > .02
    page.add_step('invert')
    assert not shown(page)['01.png'][empty].any()               # O vazio não virou branco


def test_a_barra_e_achada_depois_de_inverter(page):
    page.add_step('invert')
    page.scaleButton.click()
    assert [p.x() for p in page.view.bar] == [870, 970]


def test_apagar_a_referencia_nao_muda_as_outras(window, page):  # noqa: F811
    page.imageList.setCurrentRow(1)
    page.run_equalization()
    before = shown(page)
    page.delete_photo('01.png')
    page.add_step('invert'), page.remove_step(1)
    after = shown(page)
    assert len(after) == 2 and all(np.array_equal(after[n], before[n]) for n in after)
    for _ in range(3):
        window.undo()
    assert equal(shown(page), before)
