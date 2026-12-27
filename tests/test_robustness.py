"""
Arquivos ruins, valores estranhos e o caminho inteiro pela janela, da pasta de fotos ao número.

Um problema conhecido e ainda não corrigido entra aqui com pytest.mark.xfail(strict=True): quando
for corrigido, o teste passa a acusar que a marca deve ser retirada.
"""
import os
import sys

import cv2
import numpy as np
import pytest

if sys.platform.startswith('linux') and not os.environ.get('DISPLAY'):
    pytest.skip('sem tela disponível', allow_module_level=True)

from PIL import Image
from PySide6.QtWidgets import QMessageBox

import photos
from depth_processing import load_csv_data, thicknesses
from known_shapes import SHAPES, irregular_positions, photographs
from pores import POOR, Settings, analyse, reliability
from project import FOLDERS, ProjectError, load_project
from test_window import app, window  # noqa: F401


@pytest.fixture
def warnings(monkeypatch, window):
    """Os textos dos avisos que apareceriam na tela."""
    shown = []
    for kind in ('information', 'warning', 'critical'):
        monkeypatch.setattr(QMessageBox, kind, lambda parent, title, text, *args: shown.append(text))
    return shown


def save(folder, images, names=None):
    folder.mkdir(exist_ok=True)
    for i, image in enumerate(images):
        cv2.imwrite(str(folder / (names[i] if names else f'{i:02}.png')), image)
    return folder


def plain(count=4, tone=200):
    return [np.full((60, 80), tone, np.uint8) for _ in range(count)]


# O caminho inteiro

def measure_in_window(window, folder, positions, pixel):
    images, volume = window.page_images, window.page_volume
    assert images.open_folder(folder)
    images.combo_strategy.setCurrentIndex(images.combo_strategy.findData('centerAvg'))
    images.heights.update(zip(images.names(), map(str, positions)))
    images.unitCombo.setCurrentIndex(images.unitCombo.findData('μm'))
    images.on_heights_changed()
    volume.set_pixel_size(pixel, 'μm')
    volume.threshold_spin.setValue(110)
    window.open_pores()
    window.pores_window.measure()
    return window.pores_window.analysis


@pytest.mark.parametrize('name', ('esfera', 'elipsoide inclinado', 'cilindro inclinado'))
def test_da_pasta_ao_volume_do_poro(window, tmp_path, name):
    shape = SHAPES[name]()
    positions = irregular_positions(shape.height, 40, np.random.default_rng(1)).round(4)
    folder = save(tmp_path / 'forma', photographs(shape, positions, 0.5))
    result = measure_in_window(window, folder, positions, 0.5)
    assert result.pores['volume'][0] == pytest.approx(shape.volume, rel=0.02)
    assert result.pores['size_z'][0] < shape.height
    # O mesmo número depois de salvar, abrir outra coisa e reabrir
    path = tmp_path / 'forma.rec3d'
    assert window.write_project(path)
    window.page_images.open_folder(save(tmp_path / 'outra', plain()))
    assert window.open_project(path)
    window.open_pores()
    window.pores_window.measure()
    assert window.pores_window.analysis.pores['volume'] == pytest.approx(result.pores['volume'], rel=1e-9)


def test_reduzir_as_fotos_corrige_a_escala(window, tmp_path):
    """Lado ímpar: a foto reduzida não tem exatamente metade dos px."""
    shape = SHAPES['esfera'](side=60.5)
    positions = np.linspace(0, shape.height, 41).round(4)
    folder = save(tmp_path / 'forma', photographs(shape, positions, 0.5))
    before = measure_in_window(window, folder, positions, 0.5).pores['volume'][0]
    window.page_images.downsample_50Button.click()
    window.pores_window.load_photos()
    window.pores_window.measure()
    assert window.pores_window.analysis.pores['volume'][0] == pytest.approx(before, rel=0.03)


# Arquivos

def test_vazio_ou_de_texto_fica_de_fora_com_aviso(window, warnings, tmp_path):
    folder = save(tmp_path / 'a', plain())
    (folder / '04.png').write_bytes(b'')
    (folder / '05.png').write_text('isto não é uma foto')
    assert window.page_images.open_folder(folder)
    assert window.page_images.names() == ['00.png', '01.png', '02.png', '03.png']
    assert any('04.png' in text and '05.png' in text for text in warnings)


@pytest.mark.parametrize('suffix', ('png', 'jpg'))
def test_cortado_pela_metade_fica_de_fora_com_aviso(window, warnings, tmp_path, suffix):
    folder = save(tmp_path / 'a', plain())
    noise = np.random.default_rng(0).integers(0, 255, (60, 80), np.uint8)
    data = cv2.imencode(f'.{suffix}', noise)[1].tobytes()
    (folder / f'04.{suffix}').write_bytes(data[:len(data) // 2])
    window.page_images.open_folder(folder)
    assert window.page_images.names() == ['00.png', '01.png', '02.png', '03.png']
    assert any(f'04.{suffix}' in text for text in warnings)


def test_tiff_com_varias_paginas_avisa_ou_abre_todas(window, warnings, tmp_path):
    """O Fiji e os tomógrafos salvam o stack inteiro em um TIFF só."""
    folder = tmp_path / 'a'
    folder.mkdir()
    pages = [Image.fromarray(p) for p in plain(5)]
    pages[0].save(folder / 'stack.tif', save_all=True, append_images=pages[1:])
    window.page_images.open_folder(folder)
    assert len(window.page_images.names()) == 5 or warnings


def test_numeros_sem_zero_na_frente_ficam_em_ordem(window, tmp_path):
    names = [f'{i}.png' for i in range(1, 12)]
    window.page_images.open_folder(save(tmp_path / 'a', plain(11), names))
    assert window.page_images.names() == names


@pytest.mark.parametrize('mode', ('RGBA', 'P', 'LA', '1', 'I;16', 'F', 'CMYK'))
def test_formatos_de_cor_mantem_os_tons(tmp_path, mode):
    gray = np.random.default_rng(0).integers(0, 256, (40, 50), np.uint8)
    gray[0, :2] = 0, 255
    expected = np.where(gray > 128, 255, 0) if mode == '1' else gray
    if mode == 'RGBA':
        image = Image.fromarray(np.dstack([gray, gray, gray, gray]))        # A transparência não conta
    elif mode == 'I;16':
        image = Image.fromarray(gray.astype(np.uint16) * 257)
    elif mode == '1':
        image = Image.fromarray(gray > 128)
    else:
        image = Image.fromarray(gray).convert(mode)
    path = tmp_path / ('foto.tif' if mode in ('F', 'CMYK') else 'foto.png')
    image.save(path)
    found = photos.to_uint8(photos.read(path))
    found = found if found.ndim == 2 else cv2.cvtColor(found, cv2.COLOR_BGR2GRAY)
    assert np.abs(found.astype(int) - expected).max() <= 1


def test_nome_com_acento_e_simbolos(window, tmp_path):
    names = ['Aço ção μm (1).png', 'Aço ção μm (2).png']
    window.page_images.open_folder(save(tmp_path / 'Lâminas nº 3', plain(2), names))
    assert window.page_images.names() == names


@pytest.mark.parametrize('content', (b'', b'PK\x03\x04 cortado', b'{}'))
def test_projeto_danificado_nao_apaga_as_fotos(tmp_path, content):
    folders = [tmp_path / n for n in FOLDERS]
    for folder in folders:
        save(folder, plain(2))
    (tmp_path / 'ruim.rec3d').write_bytes(content)
    with pytest.raises(ProjectError):
        load_project(tmp_path / 'ruim.rec3d', *folders)
    assert all(len(list(f.iterdir())) == 2 for f in folders)


# Alturas

@pytest.mark.parametrize('text, expected', (
    ('00.png;12,7\n', {'00.png': 12.7}), ('00.png,12.7\n', {'00.png': 12.7}), ('00.png\t12,7\n', {'00.png': 12.7}),
    ('00.png,"12,7"\n', {'00.png': 12.7}), ('nome;altura\n00.png;12\n01.png;abc\n', {'00.png': 12}),
))
def test_alturas_do_csv(tmp_path, text, expected):
    (tmp_path / 'a.csv').write_text(text, encoding='utf-8')
    assert load_csv_data(tmp_path / 'a.csv') == expected


def test_csv_ambiguo_nao_vira_numero_errado(tmp_path):
    (tmp_path / 'a.csv').write_text('00.png,12,7\n01.png,11,2\n')
    assert load_csv_data(tmp_path / 'a.csv') in ({}, {'00.png': 12.7, '01.png': 11.2})


@pytest.mark.parametrize('strategy', ('troughNext', 'centerAvg', 'troughPrevious'))
def test_altura_decrescente_da_a_mesma_espessura(strategy):
    up = np.array([0, 1, 1.5, 4, 4.2])
    assert thicknesses(up, strategy) == pytest.approx(thicknesses(10 - up, strategy))


# Volumes extremos: um número sem sentido não pode aparecer como confiável

@pytest.mark.parametrize('tone', (0, 20, 200, 255))
@pytest.mark.parametrize('shape', ((1, 60, 60), (5, 60, 60), (5, 3, 3), (5, 1, 1)))
def test_foto_lisa_nunca_e_confiavel(tone, shape):
    result = analyse(np.full(shape, tone, np.uint8), np.ones(shape[0]), (1, 1), Settings(110))
    summary = result.summary()
    assert 0 <= summary['porosity'] <= 1
    level = reliability(result, summary)
    assert level['volume'] == level['shape'] == POOR and level['porosity'] != 'good'
