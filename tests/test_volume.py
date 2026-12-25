import numpy as np
import pytest
from PIL import Image
from scipy.interpolate import interp1d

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
    profile = vm.get_slice_texture('x', 0)[:, 0]
    # Centros das camadas: z = 1, 3, 5 e 21; pixel z tem centro em z + 0,5
    expected = np.interp(np.arange(36) + 0.5, [1, 3, 5, 21], [0, 80, 160, 240])
    np.testing.assert_allclose(profile, expected, atol=0.51)


def test_linear_com_uma_camada():
    vm = manager([90], [5])
    vm.set_interpolation('adaptive')
    assert (vm.get_slice_texture('x', 0) == 90).all()


@pytest.mark.parametrize('shape', [(10, 7), (10, 7, 3)])
def test_cubica_igual_a_uma_spline_por_coluna(shape):
    raw = np.random.default_rng(0).integers(0, 256, shape).astype(np.uint8)
    vm = manager(range(10), [6, 6, 1, 2, 2, 2, 2, 4, 5, 2])
    centers, pixels = vm._z_positions()
    columns = raw.reshape(10, -1)
    expected = np.stack([
        interp1d(centers, c, kind='cubic', fill_value='extrapolate')(pixels) for c in columns.T
    ], axis=1).clip(0, 255).reshape(-1, *shape[1:])
    np.testing.assert_allclose(vm._interpolate_cubic(raw), expected, atol=0.51)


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
