"""Fotos na memória, formatos de arquivo e profundidade de bits."""
import threading

import cv2
import numpy as np
import pytest

import image_processing as ip
import photos
from depth_processing import load_csv_data
from photos import PhotoStore
from volume_processing import VolumeManager


def image(seed=0, shape=(30, 40), top=256, dtype=np.uint8):
    return np.random.default_rng(seed).integers(0, top, shape).astype(dtype)


def test_leitura_ve_a_versao_nova_antes_da_gravacao(tmp_path, monkeypatch):
    store, gate, encode = PhotoStore(), threading.Event(), photos._encode
    monkeypatch.setattr(photos, '_encode', lambda *args: (gate.wait(5), encode(*args)))
    path = tmp_path / '0.png'
    stamps = [store.stamp(path)]
    for seed in range(3):
        store.write(path, image(seed))
        stamps.append(store.stamp(path))
    assert np.array_equal(store.read(path), image(2)) and not path.exists()
    assert len({str(s) for s in stamps}) == 4
    gate.set()
    store.flush()
    assert np.array_equal(cv2.imread(str(path), -1), image(2))
    assert store.stamp(path) == stamps[-1]                        # Gravar não é uma mudança


def test_arquivo_trocado_por_fora_e_relido(tmp_path):
    store, path = PhotoStore(), tmp_path / '0.png'
    store.write(path, image(0))
    store.flush()
    before = store.stamp(path)
    cv2.imwrite(str(path), image(1, (31, 40)))
    assert store.info(path)[0] == (30, 40) or store.stamp(path) != before
    assert np.array_equal(store.read(path), image(1, (31, 40)))
    path.unlink()
    assert store.stamp(path) is None


def test_limite_de_memoria(tmp_path):
    store = PhotoStore(limit=3 * 30 * 40)
    for i in range(12):
        store.write(tmp_path / f'{i}.png', image(i))
    store.flush()
    store.read(tmp_path / '0.png')
    kept = [e for e in store._entries.values() if e.image is not None]
    assert len(kept) <= 3
    for i in range(12):
        assert store.info(tmp_path / f'{i}.png')[0] == (30, 40)
        assert np.array_equal(store.read(tmp_path / f'{i}.png'), image(i))


def test_erro_de_gravacao_aparece(tmp_path):
    store = PhotoStore()
    store.write(tmp_path / 'nao existe' / '0.png', image())
    with pytest.raises(OSError):
        store.flush()
    store.flush()                                                 # O erro é avisado uma vez


@pytest.mark.parametrize('name', ['foto.png', 'foto.jpg', 'foto.JPEG', 'foto.bmp', 'foto.tif', 'foto.tiff'])
def test_gravar_nao_perde_qualidade_e_aceita_acentos(tmp_path, name):
    folder = tmp_path / 'João ção'
    folder.mkdir()
    for shape in ((30, 40), (30, 40, 3)):
        store = PhotoStore()
        store.write(folder / name, image(1, shape))
        store.flush()
        assert np.array_equal(PhotoStore().read(folder / name), image(1, shape))


def test_jpg_nao_muda_com_operacoes_que_se_anulam(tmp_path):
    path = tmp_path / '0.jpg'
    smooth = cv2.GaussianBlur(image(0, (64, 64, 3)), (0, 0), 3)
    cv2.imwrite(str(path), smooth)
    before = photos.read(path)
    for _ in range(4):
        ip.apply_inversion(tmp_path)
        photos.flush()
    assert np.array_equal(PhotoStore().read(path), before)


def test_tiff_entra_no_stack(tmp_path):
    cv2.imwrite(str(tmp_path / '0.tiff'), image())
    cv2.imwrite(str(tmp_path / '1.TIF'), image())
    assert len(ip.list_photos(tmp_path)) == 2
    assert ip.apply_inversion(tmp_path) == 2
    assert VolumeManager().load_stack(tmp_path)


# 12 bits

@pytest.fixture
def deep(tmp_path):
    """Três fotos de 12 bits; só a última chega perto do branco."""
    stack = [image(i, top=top, dtype=np.uint16) for i, top in enumerate((900, 2000, 4096))]
    for i, img in enumerate(stack):
        cv2.imwrite(str(tmp_path / f'{i}.tif'), img)
    return tmp_path, stack


@pytest.mark.parametrize('run', [
    lambda d: ip.apply_downsampling(d, 1.0), lambda d: ip.apply_blur(d, 3), lambda d: ip.apply_blur(d, 9),
    ip.apply_grayscale, lambda d: ip.apply_crop(d, 0, 0, 40, 30), lambda d: ip.convert_to_8_bits(d),
])
def test_12_bits_mantem_o_brilho_relativo(deep, run):
    folder, stack = deep
    reference = VolumeManager()
    assert reference.load_stack(folder)
    run(folder)
    result = VolumeManager()
    assert result.load_stack(folder) and result.is_grayscale
    means = reference.volume.mean(axis=(1, 2))
    np.testing.assert_allclose(result.volume.mean(axis=(1, 2)), means, rtol=0.06)


def test_equalizar_e_inverter_12_bits(deep):
    folder, stack = deep
    ip.apply_inversion(folder)
    assert np.array_equal(photos.read(folder / '0.tif'), 4095 - stack[0])
    ip.apply_inversion(folder)
    ip.run_stack_equalization(folder, folder / '2.tif')
    volume = VolumeManager()
    assert volume.load_stack(folder)
    np.testing.assert_allclose(volume.volume.mean(axis=(1, 2)), 127, atol=3)


# CSV

@pytest.mark.parametrize('text, encoding', [
    ('Arquivo,Valor\n00.png,12.7\nção.png,-3\n', 'utf-8'),
    ('Arquivo;Valor\n00.png;12,7\nção.png;-3\n', 'cp1252'),
    ('Arquivo;Valor\r\n00.png;12,7;x\r\nção.png; -3 \r\n', 'utf-8-sig'),
    ('00.png\t12,7\nção.png\t-3\nruim.png\tnan\nvazia.png\t\n', 'utf-8'),
])
def test_csv_de_qualquer_excel(tmp_path, text, encoding):
    path = tmp_path / 'alturas.csv'
    path.write_bytes(text.encode(encoding))
    assert load_csv_data(path) == {'00.png': 12.7, 'ção.png': -3}
