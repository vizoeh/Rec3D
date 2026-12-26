"""Os arquivos exportados abrem de novo com as mesmas medidas."""
import csv

import numpy as np
import pytest
import pyvista as pv
from PIL import Image

import exporting
from exporting import (ExportError, label_pages, pore_mesh, slice_pages, solid_mesh, uniform_slices, write_mesh,
                       write_table, write_tiff)
from pores import Settings, analyse


@pytest.fixture
def volume():
    volume = np.full((4, 40, 50), 200, np.uint8)
    volume[1:3, 10:20, 15:35] = 20
    return volume


THICKNESS = np.array([1, 0.5, 1.5, 1])


def read_tiff(path):
    with Image.open(path) as image:
        pages = []
        for i in range(image.n_frames):
            image.seek(i)
            pages.append(np.array(image))
        image.seek(0)
        return np.stack(pages), image.tag_v2[270], float(image.tag_v2[282]), float(image.tag_v2[283])


def test_fatias_iguais_cobrem_a_altura():
    centres, step, layers = uniform_slices(THICKNESS, 0.5)
    assert len(centres) == 8 and step == 0.5
    assert layers.tolist() == [0, 0, 1, 2, 2, 2, 3, 3]
    centres, step, layers = uniform_slices([1, 0, 1], 0.3)     # O passo se ajusta à altura
    assert step * len(centres) == pytest.approx(2) and 1 not in layers


def test_tiff_guarda_o_volume_e_o_tamanho_do_voxel(volume, tmp_path):
    path = tmp_path / 'v.tif'
    pages = slice_pages(volume, THICKNESS, 0.5)
    write_tiff(path, pages, 8, volume.shape[1:], volume.dtype, (0.25, 0.5), 0.5, 'μm')
    data, description, x, y = read_tiff(path)
    assert np.array_equal(data, volume[[0, 0, 1, 2, 2, 2, 3, 3]])
    assert 'slices=8\nunit=micron\nspacing=0.5\n' in description
    assert (x, y) == pytest.approx((4, 2))
    assert [f.name for f in tmp_path.iterdir()] == ['v.tif']


def test_suavizar_e_linear_entre_os_centros():
    volume = np.stack([np.full((2, 2), v, np.uint8) for v in (0, 99, 100)])
    values = [int(p[0, 0]) for p in slice_pages(volume, [2, 0, 2], 0.5, smooth=True)]
    assert values == [0, 0, 12, 38, 62, 88, 100, 100]


def test_cor_e_tiff_grande_demais(tmp_path):
    color = np.random.default_rng(0).integers(0, 255, (3, 8, 9, 3), dtype=np.uint8)
    write_tiff(tmp_path / 'c.tif', iter(color), 3, color.shape[1:], color.dtype, (1, 1), 1, 'px')
    assert np.array_equal(read_tiff(tmp_path / 'c.tif')[0], color)
    with pytest.raises(ExportError):
        write_tiff(tmp_path / 'g.tif', iter(()), 2000, (2000, 2000), np.uint8, (1, 1), 1, 'px')
    assert not (tmp_path / 'g.tif').exists()


def test_mapa_tem_o_volume_de_cada_poro(volume, tmp_path):
    volume[0:2, 30:35, 5:10] = 20
    result = analyse(volume, THICKNESS, (1, 1), Settings())
    write_tiff(tmp_path / 'm.tif', label_pages(result, 0.5), 8, result.shape, np.uint16, (1, 1), 0.5, 'μm')
    data = read_tiff(tmp_path / 'm.tif')[0]
    assert (np.bincount(data.ravel())[1:] * 0.5).tolist() == result.pores['volume'].tolist() == [400, 37.5]
    only = np.stack(list(label_pages(result, 0.5, ignored=[1])))
    assert set(np.unique(only)) == {0, 2}


def edges_are_closed(mesh):
    """Toda aresta pertence a um número par de triângulos: a superfície não tem furos."""
    _, index = np.unique(mesh.points, axis=0, return_inverse=True)
    faces = index.ravel()[mesh.regular_faces]
    edges = np.sort(np.concatenate([faces[:, [i, (i + 1) % 3]] for i in range(3)]), axis=1)
    return not (np.unique(edges, axis=0, return_counts=True)[1] % 2).any()


@pytest.mark.parametrize('name', ['p.stl', 'p.ply'])
def test_malha_fechada_com_o_volume_dos_poros(volume, tmp_path, name):
    result = analyse(volume, THICKNESS, (0.5, 0.25), Settings())
    mesh, resolution = pore_mesh(result)
    write_mesh(tmp_path / name, mesh)
    saved = pv.read(tmp_path / name)
    assert resolution == 1 and edges_are_closed(saved)
    assert saved.volume == pytest.approx(result.pores['volume'][0], rel=1e-5)
    # Mesma orientação da área Volume: X e Z invertidos
    assert saved.bounds == pytest.approx((25 - 17.5, 25 - 7.5, 2.5, 5, 1, 3), abs=1e-5)


def test_malha_do_material_usa_recorte_e_limiar(volume):
    box = ((0.5, 3), (0, 40), (0, 50))
    mesh, _ = solid_mesh(volume, THICKNESS, (1, 1), box, 100)
    assert mesh.volume == pytest.approx(2.5 * 2000 - 2 * 200)
    assert solid_mesh(volume, THICKNESS, (1, 1), box, 255) is None


@pytest.mark.parametrize('decimal, delimiter', [(',', ';'), ('.', ',')])
def test_tabela_no_formato_do_idioma(tmp_path, decimal, delimiter):
    path = tmp_path / 't.csv'
    write_table(path, ["Nº", "Área"], [[1, 0.5], [2, None], [3, float('nan')]], decimal)
    assert path.read_bytes().startswith(b'\xef\xbb\xbf')
    with open(path, encoding='utf-8-sig', newline='') as file:
        assert list(csv.reader(file, delimiter=delimiter)) == [
            ["Nº", "Área"], ["1", f"0{decimal}5"], ["2", ""], ["3", ""]]


def test_falha_mantem_o_arquivo_anterior(tmp_path):
    path = tmp_path / 'a.csv'
    path.write_text('antes')

    def broken(temp):
        with open(temp, 'w') as file:
            file.write('meio')
        raise OSError('disco cheio')

    with pytest.raises(OSError):
        exporting._replace(path, broken)
    assert path.read_text() == 'antes' and len(list(tmp_path.iterdir())) == 1
