import numpy as np
import pytest
from PIL import Image
from scipy.interpolate import PchipInterpolator

from depth_processing import calculate, thicknesses
from volume_processing import VolumeManager, to_uint8


def manager(layers, thicknesses, width=2):
    vm = VolumeManager()
    vm.volume = np.array(layers, np.uint8)[:, None, None] * np.ones((1, 1, width), np.uint8)
    vm.dims = vm.volume.shape
    vm.is_grayscale = True
    starts = np.cumsum([0, *thicknesses[:-1]])
    vm.set_layer_data(list(zip(starts, thicknesses)))
    return vm


def test_linear_respeita_espessuras_irregulares():
    vm = manager([0, 80, 160, 240], [2, 2, 2, 30])
    vm.set_interpolation('adaptive')
    profile = vm.get_side('x', 0, rows=36)[:, 0]
    # Centros das camadas: z = 1, 3, 5 e 21; pixel z tem centro em z + 0,5
    expected = np.interp(np.arange(36) + 0.5, [1, 3, 5, 21], [0, 80, 160, 240])
    np.testing.assert_allclose(profile, expected, atol=0.51)


def test_linear_com_uma_camada():
    vm = manager([90], [5])
    vm.set_interpolation('adaptive')
    assert (vm.get_side('x', 0) == 90).all()


@pytest.mark.parametrize('shape', [(10, 7), (10, 7, 3)])
def test_cubica_igual_a_uma_curva_por_coluna(shape):
    raw = np.random.default_rng(0).integers(0, 256, shape).astype(np.uint8)
    vm = manager(range(10), [6, 6, 1, 2, 2, 2, 2, 4, 5, 2])
    pixels = np.arange(32) + 0.5
    centers = vm.z_cumulative - vm.z_thicknesses / 2
    columns = raw.reshape(10, -1)
    expected = np.stack([
        PchipInterpolator(centers, c)(pixels.clip(centers[0], centers[-1])) for c in columns.T
    ], axis=1).reshape(-1, *shape[1:])
    np.testing.assert_allclose(vm._interpolate_cubic(raw, pixels), expected, atol=0.51)


@pytest.mark.parametrize('count', [1, 2, 3, 10])
def test_cubica_so_usa_tons_entre_os_das_fotos_vizinhas(count):
    layers = [90, 200, 60, 250, 0, 0, 130, 120, 255, 10][:count]
    vm = manager(layers, [30, 30, 6, 60, 30, 4, 50, 30, 8, 40][:count])
    vm.set_interpolation('cubic')
    rows = 500
    profile = vm.get_side('x', 0, rows=rows)[:, 0].astype(int)
    z = (np.arange(rows) + 0.5) * vm.total_z_height / rows
    centers = vm.z_cumulative - vm.z_thicknesses / 2
    after = np.searchsorted(centers, z)
    near = np.array([layers[0], *layers, layers[-1]])       # Nas pontas, a própria foto
    assert (profile >= np.minimum(near[after], near[after + 1])).all()
    assert (profile <= np.maximum(near[after], near[after + 1])).all()


def test_modo_antigo_zoom_vira_linear():
    vm = manager([0, 10], [1, 1])
    vm.set_interpolation('zoom')
    assert vm.interpolation_mode == 'adaptive'


def test_16_bits_mantem_a_ordem_de_brilho(tmp_path):
    for i, value in enumerate([255, 256, 40000, 65535]):
        Image.fromarray(np.full((4, 4), value, np.uint16)).save(tmp_path / f'{i}.tif')
    vm = VolumeManager()
    assert vm.load_stack(tmp_path)
    assert vm.is_grayscale
    assert vm.volume[:, 0, 0].tolist() == [0, 1, 156, 255]


def test_12_bits_em_arquivo_de_16():
    assert to_uint8(np.array([0, 2048, 4095], np.uint16)).tolist() == [0, 128, 255]


def test_8_bits_nao_muda():
    stack = np.array([0, 7, 255], np.uint8)
    assert to_uint8(stack) is stack


def test_imagens_de_tamanhos_diferentes_sao_recusadas(tmp_path):
    Image.new('L', (4, 4)).save(tmp_path / '0.png')
    Image.new('L', (5, 4)).save(tmp_path / '1.png')
    assert not VolumeManager().load_stack(tmp_path)


MARAGING = [12.7, 11.6, 11.5, 11.4, 11.2, 11, 10.8, 10.5, 10, 9.5]


@pytest.mark.parametrize('strategy', ['troughNext', 'centerAvg', 'troughPrevious'])
def test_espessura_nao_depende_do_fator_z(strategy):
    """Com fator 1, todas as camadas do Maraging ficavam com 1 px."""
    exact = thicknesses(MARAGING, strategy)
    for factor in (0.01, 1, 5, 50, 1000):
        vm = manager(range(10), [1] * 10)
        vm.set_layer_data(calculate(MARAGING, strategy, factor))
        np.testing.assert_allclose(vm.z_thicknesses / factor, exact)
        np.testing.assert_allclose(vm.z_edges[-1] / factor, exact.sum())
        assert vm.z_edges[0] == 0 and len(vm.z_edges) == 11


def test_inicios_sem_buraco_entre_camadas():
    layers = calculate(MARAGING, 'centerAvg', 3)
    ends = [start + size for start, size in layers]
    np.testing.assert_allclose([start for start, _ in layers], [0, *ends[:-1]], atol=1e-9)


def test_sem_alturas_cada_camada_tem_1_px():
    assert calculate([0, 0, 0], 'troughNext') == [(0, 1), (1, 1), (2, 1)]


@pytest.mark.parametrize('mode', ['none', 'adaptive', 'cubic'])
def test_camada_de_espessura_zero_nao_aparece(mode):
    """Duas fotos na mesma altura: a primeira não ocupa espaço."""
    vm = manager([10, 200, 30, 40, 50, 60], [4, 0, 4, 4, 4, 0])
    vm.set_interpolation(mode)
    profile = vm.get_side('x', 0, rows=64)[:, 0]
    assert profile.max() <= 60 and np.isfinite(profile).all()
    assert vm.get_layer_at(4)[0, 0] == 30
    assert vm.get_layer_at(16)[0, 0] == 50


def test_corte_lateral_mostra_so_o_trecho_pedido():
    vm = manager([10, 20, 30], [0.5, 0.25, 1.25])
    assert vm.get_side('x', 0, 0.5, 0.75, rows=8)[:, 0].tolist() == [20] * 8
    assert vm.get_side('x', 0, 0, 1, rows=4)[:, 0].tolist() == [10, 10, 20, 30]
