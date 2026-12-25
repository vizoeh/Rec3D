import cv2
import numpy as np
import pytest

import image_processing as ip


@pytest.fixture
def stack(tmp_path):
    rng = np.random.default_rng(0)
    images = {}
    for i in range(5):
        img = rng.integers(20 * i, 120 + 20 * i, (30, 40, 3)).astype(np.uint8)
        images[f'{i:02}.png'] = img
        cv2.imwrite(str(tmp_path / f'{i:02}.png'), img)
    return tmp_path, images


def reinhard(source, target):
    """Referência: equalização pixel a pixel, sem tabela."""
    src = cv2.cvtColor(source, cv2.COLOR_BGR2LAB).astype(np.float64)
    tgt = cv2.cvtColor(target, cv2.COLOR_BGR2LAB).astype(np.float64)
    axes = (0, 1)
    out = (tgt - tgt.mean(axes)) * (src.std(axes) / (tgt.std(axes) + 1e-5)) + src.mean(axes)
    return cv2.cvtColor(np.clip(out, 0, 255).astype(np.uint8), cv2.COLOR_LAB2BGR)


def test_equalizacao(stack):
    folder, images = stack
    ip.run_stack_equalization(folder, folder / '01.png')
    for name, img in images.items():
        expected = img if name == '01.png' else reinhard(images['01.png'], img)
        np.testing.assert_array_equal(cv2.imread(str(folder / name)), expected)


@pytest.mark.parametrize('run, expected', [
    (ip.apply_inversion, lambda i: 255 - i),
    (lambda d: ip.apply_blur(d, 4), lambda i: cv2.medianBlur(i, 5)),
    (lambda d: ip.apply_crop(d, 5, 6, 10, 100), lambda i: i[6:, 5:15]),
    (lambda d: ip.apply_downsampling(d, 0.5),
     lambda i: cv2.resize(i, (20, 15), interpolation=cv2.INTER_AREA)),
    (ip.apply_grayscale, lambda i: cv2.cvtColor(i, cv2.COLOR_BGR2GRAY)),
])
def test_filtros(stack, run, expected):
    folder, images = stack
    assert run(folder) == 5
    for name, img in images.items():
        result = cv2.imread(str(folder / name), cv2.IMREAD_UNCHANGED)
        np.testing.assert_array_equal(result, expected(img))


def test_recorte_fora_da_imagem_nao_altera_nada(stack):
    folder, images = stack
    assert ip.apply_crop(folder, 500, 500, 10, 10) == 0
    np.testing.assert_array_equal(cv2.imread(str(folder / '00.png')), images['00.png'])
