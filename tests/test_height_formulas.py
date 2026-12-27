import math

import pytest

from height_formulas import HEIGHT, REMAINING, REMOVED, diagonals_differ, heights, unusual_steps


def test_geometria_vickers():
    # O 14 é a geometria do penetrador, arredondada: diagonal média / 7
    assert 2 * math.sqrt(2) * math.tan(math.radians(68)) == pytest.approx(7, abs=0.001)


def test_profundidade_que_resta_e_a_propria_altura():
    assert heights(REMAINING, [12.7, 11.6, None, 11.4], {}) == [12.7, 11.6, None, 11.4]


def test_troca_de_indentacao_nao_cria_salto():
    # Remoção de 1 por foto. Na foto 2 a antiga ainda mede 3, e a nova, de 10, é feita na mesma superfície
    found = heights(REMAINING, [5, 4, 3, 9, 8], {2: 10})
    assert found == [5, 4, 3, 2, 1]
    # Duas trocas
    assert heights(REMAINING, [5, 4, 9, 3, 8], {1: 10, 3: 9}) == [5, 4, 3, -3, -4]


def test_troca_incompleta_nao_inventa_altura():
    assert heights(REMAINING, [5, 4, 9], {1: None}) == [5, 4, None]
    assert heights(REMAINING, [5, None, 9], {1: 10}) == [5, None, None]


def test_altura_direta_e_espessura_removida():
    assert heights(HEIGHT, [3, None, 1], {}) == [3, None, 1]
    assert heights(REMOVED, [None, 2, 1.5], {}) == [0, 2, 3.5]
    assert heights(REMOVED, [9, 2, None, 1], {}) == [0, 2, None, None]
    assert heights(REMOVED, [], {}) == []


def test_avisos():
    assert diagonals_differ(70, 76) and not diagonals_differ(70, 72)
    assert unusual_steps([10, 9, 8, 7, 60, 59]) == [4]
    assert unusual_steps([10, 9, None, 7]) == [] and unusual_steps([3, 3, 3, 3, 3, 9]) == []
