"""
Estudo de trincas e de falta de fusão: quanto do volume delas o Rec3D mede.

Uso: python benchmarks/defects_study.py

Todo o material é simulado, com volume exato (tests/known_defects.py). 1 unidade = 1 px da foto.
"""
import numpy as np

from reliability_study import EVERYTHING, parallel, percent, table
from depth_processing import thicknesses
from known_defects import crack, draw_layers, lack_of_fusion
from known_shapes import camera
from pores import SAMPLING_ERROR, Settings, analyse, pore_error

THRESHOLD = 110         # No meio entre o tom do defeito e o do metal
STEP = 4.0              # Altura entre as fotos, em px, no estudo das trincas
OPENINGS, TILTS, REPEATS = (1, 2, 3, 4, 6, 10), (90, 60, 30, 0), 12
SLICES, FUSION_TILTS, FUSION_REPEATS = (3, 5, 10, 20), (90, 45, 0), 40


def photograph(defect, step, rng, perfect=False):
    """Fotos de um defeito sozinho, a cada `step`, com a primeira em uma altura ao acaso. Devolve o volume."""
    margin = 12
    reach = np.ceil(defect.reach).astype(int) + margin
    defect.centre = np.array([reach[0], reach[1], 0.0])
    count = int(np.ceil(2 * (defect.reach[2] + step) / step)) + 1
    positions = -defect.reach[2] - step * (1 + rng.random()) + step * np.arange(count + 1)
    fine = 4
    volume = draw_layers([defect], positions, (2 * reach[1] * fine, 2 * reach[0] * fine), fine)
    h, w = volume.shape[1] // fine, volume.shape[2] // fine
    volume = volume.reshape(len(volume), h, fine, w, fine).mean(axis=(2, 4))      # A câmera junta os pontos em px
    return volume if perfect else camera(volume, 1.0, 8, int(rng.integers(1 << 30))), positions


def measure(volume, positions):
    return analyse(volume, thicknesses(positions, 'centerAvg'), (1, 1), Settings(THRESHOLD, **EVERYTHING))


def _crack(item):
    opening, tilt, seed = item
    rng = np.random.default_rng([opening, tilt, seed])
    defect = crack(rng, opening, tilt)
    result = measure(*photograph(defect, STEP, rng))
    return result.pores['volume'].sum() / defect.volume, len(result)


def cracks():
    """{(abertura, inclinação): (fração média do volume, desvio, pedaços na mediana, vezes em que nada foi achado)}"""
    items = [(o, t, s) for t in TILTS for o in OPENINGS for s in range(REPEATS)]
    found = np.array(parallel(_crack, items)).reshape(len(TILTS), len(OPENINGS), REPEATS, 2)
    return {(o, t): (found[i, j, :, 0].mean(), found[i, j, :, 0].std(ddof=1), float(np.median(found[i, j, :, 1])),
                     int((found[i, j, :, 1] == 0).sum())) for i, t in enumerate(TILTS) for j, o in enumerate(OPENINGS)}


def _fusion(item):
    slices, tilt, seed = item
    rng = np.random.default_rng([slices, tilt, seed])
    defect = lack_of_fusion(rng, tilt)
    result = measure(*photograph(defect, 2 * defect.reach[2] / slices, rng))
    if not len(result):
        return -1.0, 0, 0
    return result.pores['volume'].sum() / defect.volume - 1, len(result), result.pores['slices'].max()


def fusion():
    """{(fatias pedidas, inclinação): (erro de cada amostra, pedaços, fatias achadas)}"""
    items = [(n, t, s) for t in FUSION_TILTS for n in SLICES for s in range(FUSION_REPEATS)]
    found = np.array(parallel(_fusion, items)).reshape(len(FUSION_TILTS), len(SLICES), FUSION_REPEATS, 3)
    return {(n, t): found[i, j].T for i, t in enumerate(FUSION_TILTS) for j, n in enumerate(SLICES)}


NAMES = {90: "em pé (90°)", 60: "60°", 45: "45°", 30: "30°", 0: "deitada (0°)"}

if __name__ == '__main__':
    data = cracks()
    table(f"Trincas: volume medido / volume real (média de {REPEATS}, foto a cada {STEP:g} px)", ['Abertura (px)'] + [NAMES[t] for t in TILTS],
          [[o] + [f"{100 * data[o, t][0]:.0f}% ± {100 * data[o, t][1]:.0f}" for t in TILTS] for o in OPENINGS])
    table("Trincas: em quantos pedaços cada uma foi contada (mediana), e quantas não foram achadas", ['Abertura (px)'] + [NAMES[t] for t in TILTS],
          [[o] + [f"{data[o, t][2]:g} ({data[o, t][3]} de {REPEATS} não achadas)" for t in TILTS] for o in OPENINGS])
    data = fusion()
    table(f"Falta de fusão: erro no volume ({FUSION_REPEATS} de cada; espessura máxima de 16 px)",
          ['Fatias'] + [f"{NAMES[t]}: {w}" for t in FUSION_TILTS for w in ("erro médio", "95% dos erros até", "contada como 1")],
          [[n] + [v for t in FUSION_TILTS for v in (percent(data[n, t][0].mean()), f"{100 * np.quantile(np.abs(data[n, t][0]), .95):.0f}%",
                                                   f"{100 * (data[n, t][1] == 1).mean():.0f}%")] for n in SLICES])
