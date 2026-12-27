"""Ordem pelos números, TIFF de várias páginas, fotos danificadas e CSV com vírgula, ao abrir."""
import os
import sys
import zipfile

import cv2
import numpy as np
import pytest

if sys.platform.startswith('linux') and not os.environ.get('DISPLAY'):
    pytest.skip('sem tela disponível', allow_module_level=True)

from PIL import Image
from PySide6.QtWidgets import QFileDialog

import photo_import
import photos
from depth_processing import is_ambiguous, load_csv_data
from test_robustness import plain, save, warnings  # noqa: F401
from test_window import app, window  # noqa: F401

NATURAL = [f'{i}.png' for i in range(1, 12)]


def write_stack(path, pages, description=None, **tags):
    images = [Image.fromarray(page) for page in pages]
    if description:
        tags['description'] = description
    images[0].save(path, save_all=True, append_images=images[1:], **tags)


def copy_in(folder, target):
    target.mkdir()
    steps = []
    found = photo_import.copy_in(photos.list_photos(folder), target, lambda done, total: steps.append((done, total)))
    assert steps == [(i, steps[-1][1]) for i in range(1, len(steps) + 1)]
    return found, [f.name for f in photos.list_photos(target)]


# Ordem

@pytest.mark.parametrize('names', (
    ['1.png', '2.png', '10.png'], ['a.png', 'a1.png', 'a02.png', 'a10.png', 'b1.png'], ['00.png', '01.png', '10.png'],
    ['Foto 2 μm.png', 'foto 10 μm.png'], ['x1y9.png', 'x1y10.png', 'x2y1.png'],
))
def test_ordem_pelos_numeros(names):
    assert sorted(reversed(names), key=photos.natural_key) == names


def remake(path, change):
    """Regrava o projeto com o estado que change(estado) deixar."""
    import json
    with zipfile.ZipFile(path) as package:
        files = {i.filename: package.read(i) for i in package.infolist()}
    content = json.loads(files['project.json'])
    change(content['state'])
    files['project.json'] = json.dumps(content)
    with zipfile.ZipFile(path, 'w') as package:
        for name, data in files.items():
            package.writestr(name, data)


def test_projeto_antigo_mantem_ordem_e_alturas(window, tmp_path):
    page = window.page_images
    page.open_folder(save(tmp_path / 'a', plain(11), NATURAL))
    old = sorted(NATURAL)
    page.heights.update({name: str(i) for i, name in enumerate(old)})
    page.on_heights_changed()
    path = tmp_path / 'antigo.rec3d'
    assert window.write_project(path)
    assert window.open_project(path) and page.names() == NATURAL     # O novo abre na ordem nova

    remake(path, lambda state: state['import'].pop('natural_order'))
    assert window.open_project(path)
    assert page.names() == old and page.height_values() == list(range(11))
    # Salvo de novo, continua na ordem que tinha; a troca é uma escolha do usuário
    assert window.write_project(path) and window.open_project(path) and page.names() == old
    page.photo_actions['sort'].trigger()
    assert page.names() == NATURAL and page.heights['10.png'] == '1'


def test_desfazer_mantem_a_ordem(window, tmp_path):
    page = window.page_images
    page.open_folder(save(tmp_path / 'a', plain(11), NATURAL))
    page.move_photo('10.png', 0)
    window.undo()
    assert page.names() == NATURAL and not page.order


# TIFF de várias páginas

@pytest.mark.parametrize('dtype', (np.uint8, np.uint16, np.float32))
def test_cada_pagina_vira_uma_foto(tmp_path, dtype):
    """40 páginas: mais que as lidas de cada vez."""
    folder = tmp_path / 'a'
    folder.mkdir()
    pages = [np.random.default_rng(i).integers(0, 250, (30, 40)).astype(dtype) for i in range(40)]
    write_stack(folder / 'stack.tif', pages)
    found, names = copy_in(folder, tmp_path / 'b')
    assert names[0] == 'stack_p001.tif' and names[-1] == 'stack_p040.tif' and found.expanded == {'stack.tif': 40}
    assert not found.damaged and not found.notes
    photos.store._entries.clear()       # Relê do disco
    for name, page in zip(names, pages):
        read = photos.read(tmp_path / 'b' / name)
        assert read.dtype == dtype and np.array_equal(read, page)


def test_stack_chega_ao_volume_e_volta_as_originais(window, warnings, tmp_path):
    folder = tmp_path / 'a'
    folder.mkdir()
    write_stack(folder / 'stack.tif', [np.full((20, 30), 10 * i, np.uint8) for i in range(12)])
    page = window.page_images
    assert page.open_folder(folder) and not warnings
    page.reload_originals()
    assert len(page.names()) == 12
    assert [int(photos.read(f).max()) for f in photos.list_photos(page.stack_dir)] == [10 * i for i in range(12)]


def test_nome_da_pagina_nao_apaga_outra_foto(tmp_path):
    folder = save(tmp_path / 'a', plain(1), ['stack_p001.TIF'])
    write_stack(folder / 'stack.tif', plain(3, tone=7))
    _, names = copy_in(folder, tmp_path / 'b')
    assert len(names) == 4 and photos.read(tmp_path / 'b' / 'stack_p001.TIF').max() == 200


def test_miniatura_no_arquivo_nao_e_camada(tmp_path):
    folder = tmp_path / 'a'
    folder.mkdir()
    image = Image.fromarray(plain(1)[0])
    small = image.reduce(4)
    small.encoderinfo = {'tiffinfo': {254: 1}}
    image.save(folder / 'foto.tif', save_all=True, append_images=[small])
    assert Image.open(folder / 'foto.tif').n_frames == 2
    found, names = copy_in(folder, tmp_path / 'b')
    assert names == ['foto.tif'] and not found.notes


def test_avisa_o_que_nao_foi_lido(tmp_path):
    folder = tmp_path / 'a'
    folder.mkdir()
    write_stack(folder / 'a.tif', plain(3) + [np.zeros((9, 9), np.uint8)])
    write_stack(folder / 'b.tif', plain(1), 'ImageJ=1.54f\nimages=500\nslices=500\n')     # Mais de 4 GB, no Fiji
    write_stack(folder / 'c.tif', plain(4), 'ImageJ=1.54f\nimages=4\nchannels=2\nslices=2\n')
    write_stack(folder / 'd.tif', plain(4), 'ImageJ=1.54f\nimages=4\nslices=4\n')
    found, names = copy_in(folder, tmp_path / 'b')
    assert len(names) == 3 + 1 + 4 + 4
    assert [note[:5] for note in found.notes] == ['a.tif', 'b.tif', 'c.tif']


def test_stack_cortado_fica_todo_de_fora(tmp_path):
    folder = save(tmp_path / 'a', plain(2))
    noise = [np.random.default_rng(i).integers(0, 255, (60, 80), np.uint8) for i in range(30)]
    write_stack(folder / 'stack.tif', noise)
    data = (folder / 'stack.tif').read_bytes()
    (folder / 'stack.tif').write_bytes(data[:len(data) * 2 // 3])
    found, names = copy_in(folder, tmp_path / 'b')
    assert names == ['00.png', '01.png'] and found.damaged == ['stack.tif']


# Fotos danificadas

@pytest.mark.parametrize('suffix', ('png', 'jpg', 'bmp', 'tif'))
@pytest.mark.parametrize('part', (0.1, 0.5, 0.95))
def test_foto_cortada(tmp_path, suffix, part):
    noise = np.random.default_rng(0).integers(0, 255, (60, 80), np.uint8)
    data = cv2.imencode(f'.{suffix}', noise)[1].tobytes()
    folder = save(tmp_path / 'a', plain(1))
    (folder / f'x.{suffix}').write_bytes(data)
    (folder / f'y.{suffix}').write_bytes(data[:int(len(data) * part)])
    found, names = copy_in(folder, tmp_path / 'b')
    assert names == ['00.png', f'x.{suffix}'] and found.damaged == [f'y.{suffix}']


def test_rgb_de_16_bits_e_aceito(tmp_path):
    """O Pillow não abre; o OpenCV, sim."""
    image = np.random.default_rng(0).integers(0, 65535, (20, 30, 3), np.uint16)
    folder = tmp_path / 'a'
    folder.mkdir()
    cv2.imwrite(str(folder / 'a.tif'), image)
    cv2.imwritemulti(str(folder / 'b.tif'), [image, image])
    found, names = copy_in(folder, tmp_path / 'b')
    assert names == ['a.tif', 'b_p001.tif', 'b_p002.tif'] and not found.damaged
    assert np.array_equal(photos.read(tmp_path / 'b' / 'a.tif'), image)


# CSV com vírgula nas colunas e nos números

@pytest.mark.parametrize('text, expected', (
    ('Arquivo,Altura\na.png,12,7\nb.png,11\nc.png,-0,25\n', {'a.png': 12.7, 'b.png': 11, 'c.png': -0.25}),
    ('Arquivo,Altura,Diagonal\na.png,12,7\nb.png,11,2\n', {'a.png': 12, 'b.png': 11}),
    ('Arquivo,Altura,Diagonal\na.png,12,7\nVDepth,3\n', {'a.png': 12, 'VDepth': 3}),
    ('a.png,12.5,7\n', {'a.png': 12.5}), ('a.png,12,ok\n', {'a.png': 12}), ('a.png,12,\n', {'a.png': 12}),
))
def test_csv_sem_duvida(tmp_path, text, expected):
    (tmp_path / 'a.csv').write_text(text)
    assert load_csv_data(tmp_path / 'a.csv') == expected and not is_ambiguous(tmp_path / 'a.csv')


@pytest.mark.parametrize('text', (
    'a.png,12,7\nb.png,11,2\n', 'a.png,12\nb.png,11,2\n', 'Arquivo,Altura,Diagonal\na.png,12,7,3,2\n'))
def test_csv_ambiguo_nao_muda_nada_e_explica(window, warnings, tmp_path, monkeypatch, text):
    path = tmp_path / 'a.csv'
    path.write_text(text)
    assert load_csv_data(path) == {} and is_ambiguous(path)
    page = window.page_images
    page.open_folder(save(tmp_path / 'fotos', plain(2), ['a.png', 'b.png']))
    monkeypatch.setattr(QFileDialog, 'getOpenFileName', lambda *a, **k: (str(path), ''))
    page.import_csv()
    assert page.height_values() == [None, None] and len(warnings) == 1 and '12.7' in warnings[0]
