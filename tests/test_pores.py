"""Poros de tamanho conhecido: volume, forma, exclusões e intervalo de confiança."""
import cv2
import numpy as np
import pytest

from pores import (CAUTION, GOOD, POOR, SAMPLING_ERROR, PoresCancelled, Settings, analyse, pore_error, reliability)

LIGHT, DARK = 200, 20


def block(shape=(6, 60, 80)):
    return np.full(shape, LIGHT, np.uint8)


def spheres(centres, radius, thickness, size, pixel=1.0):
    """Volume com esferas cortadas nos centros de camadas irregulares."""
    middle = np.cumsum(thickness) - np.asarray(thickness) / 2
    y, x = (np.mgrid[:size, :size] + 0.5) * pixel
    volume = np.full((len(thickness), size, size), LIGHT, np.uint8)
    for (cx, cy, cz), r in zip(centres, np.broadcast_to(radius, len(centres))):
        for k, z in enumerate(middle):
            if abs(z - cz) < r:
                volume[k][(x - cx) ** 2 + (y - cy) ** 2 < r * r - (z - cz) ** 2] = DARK
    return volume


def test_volume_usa_a_espessura_de_cada_camada():
    volume = block()
    volume[1:4, 10:20, 30:50] = DARK
    thickness = [1, 0.5, 2, 0.25, 1, 1]
    result = analyse(volume, thickness, (0.5, 2), Settings())
    assert len(result) == 1
    pore = {key: values[0] for key, values in result.pores.items()}
    assert pore['volume'] == pytest.approx(200 * 0.5 * 2 * 2.75)
    assert (pore['size_x'], pore['size_y'], pore['size_z']) == pytest.approx((10, 20, 2.75))
    assert (pore['x'], pore['y'], pore['z']) == pytest.approx((20, 30, 1 + 2.75 / 2))
    assert (pore['layers'], pore['slices'], pore['cut']) == (3, 1, False)
    summary = result.summary()
    assert summary['porosity'] == pytest.approx(200 * 2.75 / (60 * 80 * 5.75))
    assert summary['layer_fraction'][1] == pytest.approx(200 / 4800)


def test_unidade_nao_muda_a_porosidade_nem_a_forma():
    volume = spheres([(40, 40, 15)], 10, [2] * 15, 80)
    a = analyse(volume, [2] * 15, (1, 1), Settings())
    b = analyse(volume, [0.002] * 15, (0.001, 0.001), Settings())
    assert a.summary()['porosity'] == pytest.approx(b.summary()['porosity'])
    assert b.pores['major'] == pytest.approx(a.pores['major'] / 1000)


def test_esfera_com_camadas_irregulares():
    rng = np.random.default_rng(1)
    thickness = rng.uniform(0.5, 3, 40)
    volume = spheres([(60, 60, thickness.sum() / 2)], 25, thickness, 120)
    pore = analyse(volume, thickness, (1, 1), Settings()).pores
    assert pore['volume'][0] == pytest.approx(4 / 3 * np.pi * 25 ** 3, rel=0.02)
    assert pore['diameter'][0] == pytest.approx(50, rel=0.01)
    for axis in ('major', 'middle', 'minor'):
        assert pore[axis][0] == pytest.approx(50, rel=0.03)


def test_eixos_e_inclinacao_de_um_poro_alongado():
    volume = block((40, 60, 60))
    volume[5:35, 28:32, 28:32] = DARK           # Coluna ao longo de Z
    volume[10:12, 5:7, 10:50] = DARK            # Barra deitada
    pore = analyse(volume, np.ones(40), (1, 1), Settings()).pores
    assert pore['tilt'] == pytest.approx([90, 0], abs=0.5)
    assert pore['major'][0] > 6 * pore['middle'][0]


def test_objetos_se_juntam_pela_quina_e_so_se_tocam():
    volume = block()
    volume[2, 10:16, 10:16] = DARK
    volume[3, 16:22, 16:22] = DARK              # Só a quina encosta, na camada seguinte
    volume[3, 40:46, 10:16] = DARK              # Separado
    volume[4, 47:53, 10:16] = DARK              # Um px de distância do anterior
    assert len(analyse(volume, np.ones(6), (1, 1), Settings())) == 3


def test_linha_seguinte_da_foto_nao_e_vizinha():
    volume = block()
    volume[2, 10:16, 74:] = DARK
    volume[3, 11:17, :6] = DARK
    assert len(analyse(volume, np.ones(6), (1, 1), Settings())) == 2


def test_igual_ao_rotulador_do_scipy():
    from scipy import ndimage
    rng = np.random.default_rng(3)
    noise = np.stack([cv2.GaussianBlur(rng.random((90, 110)), (0, 0), 1.5) for _ in range(8)])
    volume = np.where(noise < np.quantile(noise, 0.2), DARK, LIGHT).astype(np.uint8)
    thickness = rng.uniform(0.2, 3, 8)
    result = analyse(volume, thickness, (1, 1), Settings(min_voxels=1, skip_marks=False, skip_outside=False))
    label, count = ndimage.label(volume == DARK, np.ones((3, 3, 3)))
    expected = ndimage.sum_labels(np.ones_like(label) * thickness[:, None, None], label, range(1, count + 1))
    assert result.pores['volume'] == pytest.approx(np.sort(expected)[::-1])
    ours = np.stack([result.labels(i) for i in range(8)])
    assert len(np.unique(np.stack([ours.ravel(), label.ravel()]), axis=1).T) == count + 1


def test_camada_sem_espessura_nao_conta():
    volume = block()
    volume[2:4, 10:20, 10:20] = DARK
    volume[0, 30:40, 30:40] = DARK
    result = analyse(volume, [0, 1, 1, 0, 1, 1], (1, 1), Settings())
    assert result.pores['volume'].tolist() == [100]
    assert result.layers.tolist() == [1, 2, 4, 5]


def test_recorte_e_ruido():
    volume = block()
    volume[1:4, 10:20, 10:20] = DARK
    volume[2, 40:42, 40:42] = DARK              # 4 px: ruído
    result = analyse(volume, np.ones(6), (1, 1), Settings(), box=((0, 2.5), (5, 60), (15, 80)))
    assert result.pores['volume'][0] == pytest.approx(10 * 5 * 1.5)
    assert result.pores['cut'][0]
    assert result.summary()['noise'] == pytest.approx(4 * 0.5 / (55 * 65 * 2.5))


def diamond(photo, x, y, half):
    corners = np.array([(x, y - half), (x + half, y), (x, y + half), (x - half, y)])
    cv2.fillConvexPoly(photo, corners, DARK)


def test_indentacao_sai_da_conta_e_o_poro_redondo_fica():
    volume = block((5, 300, 400))
    for k, photo in enumerate(volume):
        diamond(photo, 100, 150, 30 - 3 * k)            # O polimento a deixa menor
        cv2.line(photo, (100, 150), (60, 200), DARK, 3)  # Trinca encostada
        cv2.circle(photo, (300, 100), 25, DARK, -1)
    result = analyse(volume, np.ones(5), (1, 1), Settings())
    assert len(result.marks) == 5
    assert np.pi * 25 ** 2 * 5 == pytest.approx(result.pores['volume'][0], rel=0.05)
    assert not any(np.hypot(x - 100, y - 150) < 15 for x, y in zip(result.pores['x'], result.pores['y']))
    assert result.excluded[0][150, 100] and not result.excluded[0][100, 300]
    assert result.summary()['excluded'] > 0.01
    kept = analyse(volume, np.ones(5), (1, 1), Settings(skip_marks=False))
    assert len(kept.marks) == 0 and kept.summary()['excluded'] == 0


def test_poro_quadrado_em_uma_foto_so_nao_e_indentacao():
    volume = block((5, 200, 200))
    diamond(volume[2], 100, 100, 30)
    result = analyse(volume, np.ones(5), (1, 1), Settings())
    assert len(result) == 1 and not result.marks


def test_fundo_na_borda_fica_fora():
    volume = block((3, 100, 100))
    volume[:, :, 90:] = DARK                            # Resina
    volume[1, 95:, :40] = 0                             # Cunha preta do alinhamento
    volume[:, 40:50, :10] = DARK                        # Poro na borda
    result = analyse(volume, np.ones(3), (1, 1), Settings())
    assert len(result) == 1 and result.pores['cut'][0]
    assert result.summary()['porosity'] == pytest.approx(300 / (3 * 9000 - 200))


def test_regiao_excluida_e_poro_ignorado():
    volume = block()
    volume[:, 10:20, 10:20] = DARK
    volume[1:3, 40:45, 40:45] = DARK
    volume[1:3, 40:44, 60:64] = DARK
    result = analyse(volume, np.ones(6), (1, 1), Settings(regions=[(5, 5, 25, 25)]))
    assert len(result) == 2
    before, after = result.summary(), result.summary(ignored=[1])
    assert before['porosity'] == pytest.approx((50 + 32) / (6 * (4800 - 400)))
    assert after['porosity'] == pytest.approx(32 / (6 * (4800 - 400) - 50))
    assert after['count'] == 1


def test_particulas_claras():
    volume = 220 - block()
    volume[1:3, 10:20, 10:20] = 250
    result = analyse(volume, np.ones(6), (1, 1), Settings(bright=True))
    assert result.pores['volume'].tolist() == [200]
    assert result.summary()['excluded'] == 0


def test_volume_sem_poros():
    result = analyse(block(), np.ones(6), (1, 1), Settings())
    summary = result.summary()
    assert len(result) == 0 and summary['porosity'] == 0
    assert reliability(result, summary)['count'] == 0


def test_cancelar():
    with pytest.raises(PoresCancelled):
        analyse(block(), np.ones(6), (1, 1), Settings(), progress=lambda done, total: done < 3)


def test_erro_por_numero_de_fatias():
    """A tabela SAMPLING_ERROR cobre 95% das esferas cortadas ao acaso."""
    rng = np.random.default_rng(0)
    step = np.exp(rng.uniform(np.log(0.05), np.log(2), 400_000))
    offset = rng.random(len(step)) * step
    estimate, hits = np.zeros(len(step)), np.zeros(len(step), int)
    for i in range(21):
        z = offset + i * step
        estimate += np.where(z < 1, np.pi * z * (1 - z), 0) * step
        hits += z < 1
    error = np.abs(estimate / (np.pi / 6) - 1)
    for slices in range(2, 9):
        assert np.quantile(error[hits == slices], 0.95) <= pore_error(slices) * 1.1
    assert pore_error(1) is None and pore_error(40) == SAMPLING_ERROR[5]


def test_intervalo_da_porosidade_cobre_o_valor_verdadeiro():
    """Discos ao acaso: em perto de 95% dos sorteios, o intervalo contém a fração verdadeira."""
    rng = np.random.default_rng(5)
    density, radius, size, inside = 0.0004, 7, 400, 0
    truth = 1 - np.exp(-density * np.pi * (radius + 0.5) ** 2)
    trials = 120
    for _ in range(trials):
        photo = np.full((size, size), LIGHT, np.uint8)
        for x, y in rng.uniform(-10, size + 10, (rng.poisson(density * (size + 20) ** 2), 2)):
            cv2.circle(photo, (int(x), int(y)), radius, DARK, -1)
        # As mesmas manchas em 10 camadas não são 10 amostras
        volume = np.repeat(photo[None], 10, axis=0)
        low, high = analyse(volume, np.ones(10), (1, 1), Settings(skip_marks=False)).summary()['interval']
        area = (cv2.circle(np.zeros((30, 30)), (15, 15), radius, 1, -1)).sum()
        truth = 1 - np.exp(-density * area)
        inside += low <= truth <= high
    assert inside / trials > 0.88


def test_confianca_cai_com_poucas_camadas():
    rng = np.random.default_rng(2)
    centres = [(x, y, 30 + rng.uniform(-5, 5)) for x in range(25, 400, 50) for y in range(25, 400, 50)]
    many = np.ones(60)
    result = analyse(spheres(centres, 10, many, 400), many, (1, 1), Settings())
    levels = reliability(result, result.summary())
    assert (levels['porosity'], levels['volume'], levels['shape']) == (GOOD, GOOD, GOOD)
    few = np.full(6, 10.0)
    result = analyse(spheres(centres, 10, few, 400), few, (1, 1), Settings())
    levels = reliability(result, result.summary())
    assert levels['shape'] == POOR and levels['volume'] in (CAUTION, POOR)


def test_limiar_proprio_de_uma_foto():
    """Uma foto mais clara que as outras: com o limiar dela, o poro volta a ter o volume certo."""
    volume = block()
    volume[1:4, 10:20, 30:50] = 80
    volume[2] += 50                                     # Poro em 130, material em 250
    general = analyse(volume, np.ones(6), (1, 1), Settings(threshold=100))
    assert general.pores['volume'].tolist() == [200, 200]           # Cortado em dois
    settings = Settings(threshold=100, own={2: 160})
    result = analyse(volume, np.ones(6), (1, 1), settings)
    assert result.pores['volume'].tolist() == [600]
    assert result.thresholds().tolist() == [100, 100, 160, 100, 100, 100]
    # O teste do limiar varia cada foto em torno do valor dela
    assert result.dark_fraction() == pytest.approx(result.summary()['porosity'])
    assert result.dark_fraction(-25) == pytest.approx(200 / (60 * 80 * 6))
    # O índice é o da foto, mesmo com parte das camadas fora do recorte
    part = analyse(volume, np.ones(6), (1, 1), settings, ((2, 6), (0, 60), (0, 80)))
    assert part.pores['volume'].tolist() == [400] and part.thresholds().tolist() == [160, 100, 100, 100]
    bright = analyse(volume, np.ones(6), (1, 1), Settings(threshold=100, own={2: 160}, bright=True))
    assert bright.dark_fraction() == pytest.approx(1 - result.dark_fraction())
