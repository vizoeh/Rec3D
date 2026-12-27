"""
O programa acerta quando a resposta é conhecida? Formas de volume exato, outro programa como
referência e mudanças que não podem alterar o resultado.

O estudo completo, com o tamanho dos erros, está em benchmarks/reliability_study.py e
docs/testes-de-confiabilidade.md.
"""
import struct

import cv2
import numpy as np
import pytest

from depth_processing import thicknesses
from exporting import label_pages, pore_mesh, write_mesh, write_tiff
from height_formulas import VICKERS_TEXT
from known_shapes import DARK, LIGHT, SHAPES, boolean_spheres, camera, irregular_positions, photographs
from pores import Settings, analyse
from scale_bar import find_scale_bar

EVERYTHING = dict(skip_marks=False, skip_outside=False)


def measure(volume, thickness=None, pixel=(1, 1), **settings):
    thickness = np.ones(len(volume)) if thickness is None else thickness
    return analyse(volume, thickness, pixel, Settings(**{'threshold': 110, 'min_voxels': 1, **EVERYTHING, **settings}))


@pytest.fixture(scope='module')
def material():
    """Material com poros ao acaso, camadas irregulares, desfoque e ruído."""
    rng = np.random.default_rng(12)
    positions = irregular_positions(40, 14, rng)
    return camera(boolean_spheres(rng, .06, 6, 160, positions)), thicknesses(positions, 'centerAvg')


# Resultado por fórmula

@pytest.mark.parametrize('name', SHAPES)
def test_volume_de_forma_exata(name):
    shape = SHAPES[name]()
    positions = irregular_positions(shape.height, 80, np.random.default_rng(3))
    pixel = 0.5
    result = measure(photographs(shape, positions, pixel), thicknesses(positions, 'centerAvg'), (pixel, pixel))
    assert len(result) == 1
    # O cone termina em uma base plana: ela cai entre duas fotos, e o erro chega a meia camada
    assert result.pores['volume'][0] == pytest.approx(shape.volume, rel=0.03 if name == 'cone' else 0.01)


def test_eixos_do_elipsoide_inclinado():
    shape = SHAPES['elipsoide inclinado']()
    pixel, positions = 0.5, np.linspace(0, shape.height, 141)
    pore = measure(photographs(shape, positions, pixel), thicknesses(positions, 'centerAvg'), (pixel, pixel)).pores
    assert [pore[a][0] for a in ('major', 'middle', 'minor')] == pytest.approx([52, 32, 24], rel=0.01)
    assert pore['tilt'][0] == pytest.approx(35, abs=0.5)


def test_porosidade_de_um_material_ao_acaso():
    """A média de muitas amostras tem de dar a porosidade exata do material."""
    found = [measure(boolean_spheres(np.random.default_rng(s), .08, 5, 150, np.arange(8) * 4.0)).summary()['porosity']
             for s in range(60)]
    assert np.mean(found) == pytest.approx(0.08, abs=3 * np.std(found) / np.sqrt(len(found)))
    assert np.std(found) / np.sqrt(len(found)) < 0.002


def test_profundidade_vickers_pela_geometria():
    """Pirâmide de 136° entre faces opostas. O programa divide a diagonal por 7; o exato é 7,0006."""
    assert VICKERS_TEXT == "(d1 + d2) / 14"
    diagonal = 50.0
    side = diagonal / np.sqrt(2)
    assert diagonal / 7 == pytest.approx(side / 2 / np.tan(np.radians(68)), rel=2e-4)


# Outro programa como referência

def test_igual_ao_scikit_image(material):
    """Volume, posição e eixos de cada poro, com camadas de mesma espessura e px que não é cúbico."""
    skimage = pytest.importorskip('skimage.measure')
    volume, _ = material
    spacing = (2.5, 0.5, 0.5)
    regions = skimage.regionprops(skimage.label(volume < 110, connectivity=3), spacing=spacing)
    regions = sorted((r for r in regions if r.num_pixels >= 20), key=lambda r: (-r.area, r.centroid))
    result = measure(volume, np.full(len(volume), spacing[0]), spacing[1:], min_voxels=20)
    pores = result.pores
    assert len(result) == len(regions) > 50
    assert pores['volume'] == pytest.approx([r.area for r in regions])
    order = np.lexsort((pores['x'], pores['y'], pores['z'], -pores['volume'].round(6)))
    # O scikit-image mede o centro do primeiro px em 0; o Rec3D, a borda
    assert (pores['z'] - 1.25)[order] == pytest.approx([r.centroid[0] for r in regions], abs=1e-6)
    solid = [i for i, r in enumerate(regions) if np.ptp(r.coords[:, 0]) >= 2]
    # O scikit-image trata cada voxel como um ponto; tirar a extensão do voxel iguala as contas
    for i in solid:
        points = regions[i].coords * spacing
        inertia = np.cov(points.T, bias=True) + np.diag(np.square(spacing)) / 12
        axes = 2 * np.sqrt(5 * np.linalg.eigvalsh(inertia)[::-1])
        k = order[i]
        assert [pores[a][k] for a in ('major', 'middle', 'minor')] == pytest.approx(axes, rel=1e-6)


def test_moedas_de_uma_foto_real():
    """
    Foto pública do scikit-image com 24 moedas e fundo desigual. Na foto corrigida, a contagem deve
    ficar em 24, com erro de uma, em uma faixa larga de limiares. Na foto crua, não fica.
    """
    photo = pytest.importorskip('skimage.data').coins()
    background = cv2.GaussianBlur(cv2.morphologyEx(photo, cv2.MORPH_OPEN, np.ones((75, 75), np.uint8)), (0, 0), 25)

    def counts(image):
        image = cv2.medianBlur(image, 7)[None]
        return [len(measure(image, bright=True, threshold=t, min_voxels=400)) for t in range(40, 100, 10)]

    assert all(abs(n - 24) <= 1 for n in counts(cv2.subtract(photo, background)))
    assert min(counts(photo)) < 10


# Mudanças que não podem alterar o resultado

def same(a, b, scale=1.0):
    assert len(a) == len(b)
    assert np.sort(a.pores['volume']) * scale == pytest.approx(np.sort(b.pores['volume']))
    assert np.sort(a.pores['major']) * scale ** (1 / 3) == pytest.approx(np.sort(b.pores['major']), rel=1e-6)
    assert a.summary()['porosity'] == pytest.approx(b.summary()['porosity'])


def test_girar_e_espelhar_nao_muda(material):
    volume, thickness = material
    original = measure(volume, thickness)
    same(original, measure(np.rot90(volume, axes=(1, 2)).copy(), thickness))
    same(original, measure(volume[:, :, ::-1].copy(), thickness))
    same(original, measure(volume[::-1].copy(), thickness[::-1]))


def test_inverter_as_fotos_e_medir_o_claro_nao_muda(material):
    volume, thickness = material
    same(measure(volume, thickness), measure(255 - volume, thickness, bright=True, threshold=255 - 109))


def test_dividir_uma_camada_em_duas_nao_muda(material):
    volume, thickness = material
    split = np.insert(thickness, 5, thickness[5] * 0.3)
    split[6] = thickness[5] * 0.7
    same(measure(volume, thickness), measure(np.insert(volume, 5, volume[5], axis=0), split))


def test_px_quatro_vezes_menores_nao_mudam(material):
    volume, thickness = material
    fine = volume.repeat(2, axis=1).repeat(2, axis=2)
    same(measure(volume, thickness, (1, 1)), measure(fine, thickness, (0.5, 0.5)))


def test_limiar_maior_nunca_diminui_a_area_escura(material):
    volume, thickness = material
    found = [measure(volume, thickness, threshold=t).summary()['porosity'] for t in range(20, 220, 20)]
    assert found == sorted(found)


# Arquivos exportados, lidos sem usar o código do programa

def stl_volume(path):
    """Volume pelo teorema da divergência, lendo os bytes do STL binário."""
    data = path.read_bytes()
    count = struct.unpack('<I', data[80:84])[0]
    assert len(data) == 84 + 50 * count
    facets = np.frombuffer(data[84:], np.dtype([('normal', '<f4', 3), ('corners', '<f4', (3, 3)), ('extra', '<u2')]))
    a, b, c = facets['corners'].astype(float).transpose(1, 0, 2)
    return abs(np.einsum('ij,ij->i', a, np.cross(b, c)).sum() / 6)


def test_stl_tem_o_volume_medido(material, tmp_path):
    volume, thickness = material
    result = measure(volume, thickness, (0.5, 0.5))
    mesh, resolution = pore_mesh(result)
    write_mesh(tmp_path / 'poros.stl', mesh)
    assert resolution == 1
    assert stl_volume(tmp_path / 'poros.stl') == pytest.approx(result.summary()['pore_volume'], rel=1e-4)


def test_tiff_aberto_por_outro_programa(tmp_path):
    tifffile = pytest.importorskip('tifffile')
    volume = boolean_spheres(np.random.default_rng(1), .05, 6, 90, np.arange(10) * 2.0)
    result = measure(volume, np.full(10, 2.0), (0.5, 0.5))
    write_tiff(tmp_path / 'mapa.tif', label_pages(result, 2.0), 10, result.shape, np.uint16, (0.5, 0.5), 2.0, 'μm')
    with tifffile.TiffFile(tmp_path / 'mapa.tif') as file:
        pages, about = file.asarray(), file.imagej_metadata
        x = file.pages[0].tags['XResolution'].value
    assert pages.shape == (10, 90, 90) and about['spacing'] == 2 and about['unit'] == 'micron' and x[0] / x[1] == 2
    assert np.bincount(pages.ravel())[1:] * 0.5 * 0.5 * 2 == pytest.approx(result.pores['volume'])


# Barra de escala

@pytest.mark.parametrize('length', (60, 137, 251))
@pytest.mark.parametrize('corner', ('right', 'left'))
def test_comprimento_da_barra(length, corner):
    rng = np.random.default_rng(length)
    photo = camera(boolean_spheres(rng, .1, 8, 1000, np.zeros(1)), 1, 6)[0][:750]
    w, h = max(length + 20, 80), 50
    x = 1000 - w - 15 if corner == 'right' else 15
    photo[690:690 + h, x:x + w] = 255
    cv2.putText(photo, '50 um', (x + 8, 712), cv2.FONT_HERSHEY_SIMPLEX, .6, 0, 2)
    photo[726:731, x + 10:x + 10 + length] = 0
    ends = find_scale_bar(photo)
    assert ends is not None
    assert ends[1][0] - ends[0][0] == pytest.approx(length, abs=1)


def test_sem_barra_nao_inventa_uma():
    rng = np.random.default_rng(2)
    for radius in (4, 12, 30):
        photo = camera(boolean_spheres(rng, .2, radius, 800, np.zeros(1)), 1, 6)[0]
        assert find_scale_bar(photo) is None and find_scale_bar(255 - photo) is None
