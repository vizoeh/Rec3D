import math

import pytest

from height_formulas import (HEIGHT, REMAINING, REMOVED, VICKERS, Expression, Formula, FormulaError, diagonals_differ,
                             heights, unusual_steps)


def value(text, **values):
    return Expression(text)(values)


def test_vickers():
    assert VICKERS.variables == ['d1', 'd2']
    assert VICKERS.expression({'d1': 70, 'd2': 77}) == pytest.approx(10.5)
    # O 7 é a geometria do penetrador, arredondada
    assert 2 * math.sqrt(2) * math.tan(math.radians(68)) == pytest.approx(7, abs=0.001)


@pytest.mark.parametrize('text, expected', [
    ('a / 7,5', 2), ('a / 7.5', 2), ('2 ^ 3 + a', 23), ('-a + 20', 5), ('2 * (a - 3,5)', 23),
    ('max(a; 2.5; 20)', 20), ('max(a, 20)', 20), ('média(a; 5)', 10), ('raiz(a + 1)', 4), ('a * tan(45)', 15),
    ('a + sin(30) * 2', 16), ('a * pi', 15 * math.pi), ('(a + 5) / 2 / 2', 5)])
def test_contas(text, expected):
    assert value(text, a=15) == pytest.approx(expected)


def test_nomes_das_medidas_na_ordem():
    assert Expression('topo - base + topo').variables == ['topo', 'base']


@pytest.mark.parametrize('text', [
    '', '  ', '7 * 2', 'd1 +', '(d1', 'd1)', 'd1 d2', 'd1, d2', 'd1,5', 'max(d1; 2,5)', 'max(3,4) + d1', 'max(d1)',
    'foo(d1)', 'sqrt', 'sqrt(d1; 2)', 'd1.real', 'd1[0]', '__import__("os").system("x")', 'd1 if d1 else 2',
    '[d1 for d1 in (1; 2)]', 'lambda: d1', 'd1 == 2', 'd1 and 2', '"a" * d1', 'd1 // 2', 'd1 % 2', 'd1 := 3',
    'True + d1', '1j * d1', 'max(*d1; 2)', 'd1 + ' * 200 + '1', '(' * 100 + 'd1' + ')' * 100 + '-', '-' * 100 + 'd1',
    'd1\x00', 'd1; d2'])
def test_formula_recusada(text):
    with pytest.raises(FormulaError):
        Expression(text)


@pytest.mark.parametrize('text, a', [('1 / a', 0), ('sqrt(a)', -1), ('a ^ 0.5', -1), ('a ^ 9 ^ 9 ^ 9', 9), ('a * 1e308', 1e9)])
def test_conta_sem_resultado(text, a):
    with pytest.raises(FormulaError):
        value(text, a=a)


def test_tipo_desconhecido():
    with pytest.raises(FormulaError):
        Formula('x', 'd1', 'outra')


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
    assert diagonals_differ(VICKERS, {'d1': 70, 'd2': 76}) and not diagonals_differ(VICKERS, {'d1': 70, 'd2': 72})
    assert not diagonals_differ(Formula('x', 'd1 + d2', HEIGHT), {'d1': 1, 'd2': 9})
    assert unusual_steps([10, 9, 8, 7, 60, 59]) == [4]
    assert unusual_steps([10, 9, None, 7]) == [] and unusual_steps([3, 3, 3, 3, 3, 9]) == []
