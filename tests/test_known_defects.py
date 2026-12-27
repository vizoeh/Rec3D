"""Trincas, falta de fusão e o seccionamento completo simulado, com resultado conhecido."""
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'benchmarks'))

import defects_study
import sectioning_study
from known_defects import crack, draw_layers, lack_of_fusion
from known_shapes import DARK


@pytest.mark.parametrize('make', [lambda rng: crack(rng, 6, 40), lambda rng: lack_of_fusion(rng, 90), lambda rng: lack_of_fusion(rng, 20)])
def test_volume_por_formula(make):
    """O volume exato dos defeitos, conferido contando pontos em uma grade fina, sem o programa."""
    defect = make(np.random.default_rng(1))
    defect.centre = np.ceil(defect.reach) + 2
    width, height, depth = 2 * defect.centre
    positions = np.arange(0.125, depth, 0.25)
    counted = np.count_nonzero(draw_layers([defect], positions, (int(4 * height), int(4 * width)), 2) == DARK)
    assert counted * 0.25 / 4 == pytest.approx(defect.volume, rel=0.01)


def measured(opening, tilt, seed=3):
    rng = np.random.default_rng(seed)
    defect = crack(rng, opening, tilt)
    result = defects_study.measure(*defects_study.photograph(defect, defects_study.STEP, rng))
    return result.pores['volume'].sum() / defect.volume, len(result)


@pytest.mark.parametrize('tilt', [90, 60, 30])
def test_trinca_larga_o_bastante(tilt):
    """Com abertura de 4 px e maior que passo x cos(inclinação), a trinca sai inteira e com o volume certo."""
    volume, pieces = measured(4, tilt)
    assert volume == pytest.approx(1, abs=0.05) and pieces == 1


def test_trinca_de_1_px_em_pe_some():
    """Limite conhecido: o desfoque da câmera clareia a trinca, e ela não passa do limiar."""
    assert measured(1, 90)[1] == 0


def test_trinca_inclinada_se_parte():
    """Limite conhecido: entre duas fotos ela anda mais do que a própria largura, e os cortes não se tocam."""
    volume, pieces = measured(2, 30)
    assert volume == pytest.approx(1, abs=0.1) and pieces > 5


def test_seccionamento_completo():
    """Material conhecido, polido, medido por Vickers, fotografado torto e com luz desigual: a porosidade volta."""
    sample = sectioning_study.Sample(0)
    result, _, to_result = sectioning_study.reconstruct(sample, len(sectioning_study.STAGES) - 1)
    truth = sample.truth(sectioning_study.analysed_area(sample, result, to_result), spacing=1)
    summary = result.summary()
    assert summary['porosity'] == pytest.approx(truth, rel=0.06)
    assert summary['interval'][0] < truth < summary['interval'][1]
