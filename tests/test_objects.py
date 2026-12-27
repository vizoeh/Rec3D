"""Fases por faixa de tom, objetos encostados e a ligação entre eles, com respostas conhecidas."""
import cv2
import numpy as np
import pytest

from pores import Settings, analyse, connection
from test_pores import DARK, LIGHT, block, diamond, spheres

SPLIT = 0.7


def together(centres, radius, size=100, layers=80, **settings):
    volume = spheres(centres, radius, np.ones(layers), size)
    return analyse(volume, np.ones(layers), (1, 1), Settings(**{'split': SPLIT, **settings}))


def round_width(result):
    """Diâmetro do círculo com a área da ligação. A borda fica entre dois px: erra 1 ou 2 px, para mais."""
    return np.sqrt(4 * result.contacts['area'][0] / np.pi)


@pytest.mark.parametrize('direction', [(1, 0, 0), (0, 0, 1), (1, 1, 0), (1, 0, 1), (1, 1, 1)])
def test_duas_esferas_encostadas(direction):
    """A seção entre duas esferas é um círculo de raio conhecido, em qualquer direção."""
    radius, apart = 15, 25
    step = np.array(direction) / np.linalg.norm(direction) * apart / 2
    centre = np.array([50, 50, 40])
    result = together([centre - step, centre + step], radius)
    whole = together([centre - step, centre + step], radius, split=0)
    assert len(whole) == 1 and len(result) == 2 and len(result.contacts['a']) == 1
    neck = 2 * np.sqrt(radius ** 2 - (apart / 2) ** 2)
    # Quem encosta na vertical tem o pescoço todo em uma foto; ele nunca é mais largo que o de verdade
    assert result.contacts['width'][0] == pytest.approx(neck, abs=2)
    assert round_width(result) == pytest.approx(neck, abs=2.5)
    assert result.pores['volume'].sum() == whole.pores['volume'].sum()
    assert result.pores['volume'][0] == pytest.approx(result.pores['volume'][1], rel=0.05)
    assert result.pores['neighbours'].tolist() == [1, 1] and result.pores['network'].tolist() == [1, 1]
    assert result.summary()['porosity'] == whole.summary()['porosity']


def test_pescoco_largo_nao_separa():
    assert len(together([(45, 50, 40), (56, 50, 40)], 15)) == 1
    assert len(together([(45, 50, 40), (56, 50, 40)], 15, split=0.97)) == 2


def test_objetos_compridos_e_irregulares_ficam_inteiros():
    volume = block((40, 120, 120))
    for k in range(5, 35):          # Um cilindro inclinado e outro deitado
        cv2.circle(volume[k], (30 + k, 30), 8, DARK, -1)
    for k in range(10, 27):
        half = int(np.sqrt(8.5 ** 2 - (k - 18) ** 2))
        volume[k, 90 - half:90 + half + 1, 10:110] = DARK
    rng = np.random.default_rng(0)      # Borda com ruído, como em uma foto
    volume = np.clip(volume + rng.normal(0, 25, volume.shape), 0, 255).astype(np.uint8)
    result = analyse(volume, np.ones(40), (1, 1), Settings(threshold=110, split=SPLIT))
    assert len(result) == 2
    fiber = {key: values for key, values in result.pores.items()}
    assert fiber['elongation'].min() > 3
    assert fiber['tilt'][0] == pytest.approx(0, abs=2)


def test_direcao_na_foto():
    """Anti-horário, a partir da horizontal."""
    volume = block((6, 120, 120))
    cv2.line(volume[2], (20, 100), (90, 30), DARK, 5)       # Sobe para a direita
    cv2.line(volume[4], (20, 10), (100, 10), DARK, 5)
    pores = analyse(volume, np.ones(6), (1, 1), Settings()).pores
    assert sorted(np.round(pores['azimuth'] + 1) % 180) == pytest.approx([1, 46], abs=1)


def test_espessura_e_pixel_reais_na_ligacao():
    radius, apart = 15, 25
    thickness = np.full(80, 1.5)
    volume = spheres([(37.5, 50, 60), (62.5, 50, 60)], radius, thickness, 200, 0.5)
    result = analyse(volume, thickness, (0.5, 0.5), Settings(split=SPLIT))
    neck = 2 * np.sqrt(radius ** 2 - (apart / 2) ** 2)
    assert result.contacts['width'][0] == pytest.approx(neck, abs=1)
    assert round_width(result) == pytest.approx(neck, abs=1.5)


def test_rede_que_atravessa():
    chain = [(x, 50, 20) for x in range(0, 101, 20)]
    result = together([*chain, (50, 15, 20)], 12, layers=40)
    found = connection(result)
    assert len(result) == 7 and found['networks'] == 2 and found['spans'] == (True, False, False)
    assert found['contacts'] == 5 and found['neighbours'] == pytest.approx(10 / 7)
    assert found['largest'] == pytest.approx(result.networks['volume'][0] / result.pores['volume'].sum())
    alone = int(np.flatnonzero(result.pores['network'] == 2)[0]) + 1
    assert connection(result, [alone])['networks'] == 1
    others = [i + 1 for i in range(7) if i + 1 != alone]
    assert connection(result, others)['spans'] == (False,) * 3


def test_partes_pequenas_ficam_com_a_vizinha():
    volume = block((3, 80, 80))
    cv2.circle(volume[1], (40, 40), 15, DARK, -1)
    volume[1, 39:42, 55:60] = DARK
    volume[1, 36:45, 59:68] = DARK          # Um pedaço de 9 x 9 preso por um fio
    assert len(analyse(volume, np.ones(3), (1, 1), Settings(split=SPLIT))) == 2
    assert len(analyse(volume, np.ones(3), (1, 1), Settings(split=SPLIT, min_voxels=100))) == 1


def test_faixa_de_tons():
    """Três fases na mesma amostra: a soma das frações é tudo."""
    volume = block((4, 100, 100))
    volume[1, 10:20, 10:40] = DARK
    volume[1:3, 50:80, 40:60] = 120
    found = [analyse(volume, np.ones(4), (1, 1), s).summary() for s in (
        Settings(threshold=60), Settings(band=(100, 140)), Settings(band=(141, 255)))]
    assert [f['count'] for f in found] == [1, 1, 1]
    assert found[1]['porosity'] == pytest.approx(30 * 20 * 2 / 40000)
    assert sum(f['porosity'] for f in found) == pytest.approx(1)
    edges = analyse(volume, np.ones(4), (1, 1), Settings(band=(120, 120)))
    assert len(edges) == 1 and edges.dark_fraction(100) > edges.dark_fraction()


def test_indentacao_sai_tambem_das_fases_claras():
    """Senão, cada fase teria um volume analisado diferente, e as frações não somariam."""
    volume = block((4, 300, 300))
    for photo in volume:
        diamond(photo, 100, 150, 30)
        cv2.circle(photo, (220, 100), 20, 250, -1)
    dark = analyse(volume, np.ones(4), (1, 1), Settings(threshold=100))
    for settings in (Settings(threshold=230, bright=True), Settings(band=(230, 255)),
                     Settings(threshold=100, band=(230, 255), dark=True)):
        bright = analyse(volume, np.ones(4), (1, 1), settings)
        assert len(bright) == 1 and len(bright.marks) == 4
        assert bright.summary()['analysed_volume'] == pytest.approx(dark.summary()['analysed_volume'], rel=0.01)


def test_vizinhos_tem_cores_diferentes():
    pytest.importorskip('PySide6.QtWidgets')
    from pores_window import neighbour_colors
    result = together([(x, y, 20) for x in range(10, 100, 20) for y in range(10, 100, 20)], 12, layers=40)
    colors = neighbour_colors(result)
    assert len(result) == 25 and (colors[result.contacts['a'] - 1] != colors[result.contacts['b'] - 1]).all()


def test_separar_sem_objetos_e_foto_cheia():
    assert len(analyse(block(), np.ones(6), (1, 1), Settings(split=SPLIT))) == 0
    assert len(analyse(block(), np.ones(6), (1, 1), Settings(split=SPLIT, bright=True))) == 1
