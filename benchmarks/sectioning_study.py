"""
Seccionamento serial completo, simulado: do material conhecido ao resultado do Rec3D.

Uso: python benchmarks/sectioning_study.py [amostras] [arquivo.npz]

Cada amostra tem poros redondos, falta de fusão e trincas. Ela é polida em passos desiguais,
medida por indentações Vickers, fotografada torta e com luz desigual, e então tratada, alinhada e
medida com as mesmas funções que o programa usa. As etapas entram uma a uma, para mostrar de onde vem o erro.
"""
import os
import sys
import tempfile

import cv2
import numpy as np

from reliability_study import parallel, percent, table
import alignment
import photos
from depth_processing import thicknesses
from known_defects import Defect, crack, draw_layers, lack_of_fusion
from known_shapes import DARK, LIGHT, camera
from pores import Settings, analyse
from treatments import fix_illumination

PIXEL = 0.585               # μm por px
SIZE = 1500, 1100           # px da foto
LAYERS, STEP = 15, 2.0      # Passo médio, em μm
MARKS = ((330, 300), (1170, 800))       # Indentações, em px da amostra
FIRST_DEPTH = 34.0          # Profundidade da indentação na primeira foto, em μm
MARGIN = 150                # Material em volta da foto, em px: aparece quando ela sai do lugar

# Cada situação acrescenta uma dificuldade à anterior
STAGES = ("Fotos perfeitas", "+ desfoque e ruído da câmera", "+ luz desigual, sem corrigir", "+ luz desigual, corrigida",
          "+ fotos tortas, alinhadas", "+ alturas lidas nas indentações")


def material(rng):
    """Defeitos em px, com z também em px. A porosidade fica perto de 2%."""
    depth = LAYERS * STEP / PIXEL
    low, high = np.array([-MARGIN, -MARGIN, -30]), np.array([SIZE[0] + MARGIN, SIZE[1] + MARGIN, depth + 30])
    place = lambda: rng.uniform(low, high)
    defects = []
    for radius in rng.lognormal(np.log(10), .35, 420):       # Poros de gás: elipsoides quase redondos
        axes = np.linalg.qr(rng.normal(size=(3, 3)))[0]
        defects.append(Defect(place(), axes, (radius, radius * rng.uniform(.8, 1)), 2 * radius * rng.uniform(.8, 1), flat=False))
    defects += [lack_of_fusion(rng, rng.uniform(0, 90), rng.uniform(40, 90), rng.uniform(10, 24), place()) for _ in range(26)]
    defects += [crack(rng, rng.uniform(3, 6), rng.uniform(45, 90), rng.uniform(30, 70), place()) for _ in range(10)]
    return defects


def polishing(rng):
    """Quanto foi removido até cada foto, em μm, com passos entre 40% e 160% do médio."""
    return np.concatenate([[0], np.cumsum(STEP * rng.uniform(.4, 1.6, LAYERS - 1))])


def marks_on(volume, removed):
    """Desenha as indentações, que encolhem com o polimento."""
    for photo, z in zip(volume, removed):
        half = 7 * (FIRST_DEPTH - z) / PIXEL / 2
        for x, y in MARKS:
            corners = np.array([(x - half, y), (x, y - half), (x + half, y), (x, y + half)]) + MARGIN
            cv2.fillPoly(photo, [np.rint(corners * 16).astype(np.int32)], DARK, cv2.LINE_AA, 4)
    return volume


def read_heights(removed, rng, error=1.0):
    """Posição de cada foto pelas diagonais: profundidade = (d1 + d2) / 14, média das duas indentações."""
    diagonal = 7 * (FIRST_DEPTH - removed) / PIXEL
    read = diagonal + rng.normal(0, error, (len(MARKS), 2, len(removed)))
    depth = read.sum(axis=1).mean(axis=0) * PIXEL / 14
    return depth[0] - depth


def lighting(rng):
    """Luz desigual de uma foto: uma rampa e um centro mais claro, até 25%, e outra exposição."""
    y, x = np.meshgrid(np.linspace(-1, 1, SIZE[1]), np.linspace(-1, 1, SIZE[0]), indexing='ij')
    a, b = rng.uniform(-.12, .12, 2)
    return ((1 + a * x + b * y - rng.uniform(0, .1) * (x * x + y * y)) * rng.uniform(.9, 1.05)).astype(np.float32)


def poses(rng):
    """Para cada foto, a matriz que leva px da amostra (com a margem) a px da foto."""
    result = []
    for k in range(LAYERS):
        angle, zoom = (rng.uniform(-3, 3), rng.uniform(.996, 1.004)) if k else (0, 1)
        matrix = cv2.getRotationMatrix2D((SIZE[0] / 2 + MARGIN, SIZE[1] / 2 + MARGIN), angle, zoom)
        matrix[:, 2] += (rng.uniform(-50, 50, 2) if k else 0) - np.array([MARGIN, MARGIN])
        result.append(matrix)
    return result


def threshold_of(volume):
    """No meio entre o tom do metal e o dos poros, como se faria olhando o histograma."""
    return round((float(np.median(volume)) + float(np.percentile(volume, .2))) / 2)


class Sample:
    """Uma amostra e tudo o que aconteceu com ela no laboratório."""

    def __init__(self, seed):
        self.rng = np.random.default_rng(seed)
        self.defects = material(self.rng)
        self.removed = polishing(self.rng)
        self.wide = SIZE[1] + 2 * MARGIN, SIZE[0] + 2 * MARGIN
        self.moved = [self._shift(d) for d in self.defects]
        self.surfaces = marks_on(draw_layers(self.moved, self.removed / PIXEL, self.wide), self.removed)
        self.poses, self.seed = poses(self.rng), seed
        self.lights = [lighting(self.rng) for _ in range(LAYERS)]
        self.heights = read_heights(self.removed, self.rng)

    @staticmethod
    def _shift(d):
        return Defect(d.centre + (MARGIN, MARGIN, 0), d.axes, d.size, d.thickness, d.lobes, d.wave, d.flat)

    def photos(self, stage):
        still = np.array([[1, 0, -MARGIN], [0, 1, -MARGIN]], float)
        result = []
        for k, surface in enumerate(self.surfaces):
            matrix = self.poses[k] if stage >= 4 else still
            image = cv2.warpAffine(surface, matrix, SIZE, flags=cv2.INTER_LINEAR)
            if stage >= 1:
                image = cv2.GaussianBlur(image.astype(np.float32), (0, 0), 1.0)
                if stage >= 2:
                    image = image * self.lights[k]
                image = image + np.random.default_rng([self.seed, k]).normal(0, 8, image.shape)
            result.append(np.clip(np.rint(image), 0, 255).astype(np.uint8))
        return np.stack(result)

    def truth(self, mask, spacing=0.2):
        """Porosidade exata do que foi analisado: `mask`, em px da amostra, entre a primeira foto e a última."""
        total, planes = 0, np.arange(spacing / 2, self.removed[-1], spacing)
        for z in planes:
            total += np.count_nonzero(draw_layers(self.moved, [z / PIXEL], self.wide)[0][mask] == DARK)
        return total / len(planes) / np.count_nonzero(mask)


def reconstruct(sample, stage):
    """O que o usuário faz no programa. Devolve a análise, as fotos tratadas e a matriz da amostra para o resultado."""
    volume = sample.photos(stage)
    if stage >= 3:
        volume = np.stack([fix_illumination(p) for p in volume])
    to_result = np.array([[1, 0, -MARGIN], [0, 1, -MARGIN]], float)
    if stage >= 4:
        with tempfile.TemporaryDirectory() as folder:
            for k, photo in enumerate(volume):
                cv2.imwrite(os.path.join(folder, f'{k:02}.png'), photo)
            found = alignment.compute_alignment(folder)
            if found.failed:
                return None
            crop = alignment.common_area(found)
            alignment.apply_alignment(found, crop)
            photos.flush()
            volume = np.stack([cv2.imread(str(f), cv2.IMREAD_UNCHANGED) for f in found.files])
        to_result = alignment._compose(found.matrices[0], sample.poses[0])
        to_result[:, 2] -= crop[:2]
    heights = sample.heights if stage >= 5 else sample.removed
    result = analyse(volume, thicknesses(heights, 'centerAvg'), (PIXEL, PIXEL), Settings(threshold_of(volume)))
    return result, volume, to_result


def analysed_area(sample, result, to_result):
    """O que o programa analisou, em px da amostra: a foto sem as indentações que ele achou."""
    kept = np.ones(result.shape, np.uint8)
    for corners in result.marks:
        cv2.fillPoly(kept, [np.rint(corners).astype(np.int32)], 0)
    return cv2.warpAffine(kept, alignment._invert(to_result), sample.wide[::-1], flags=cv2.INTER_NEAREST) > 0


OFFSETS = (-30, -20, -10, 0, 10, 20, 30)        # Tons a mais ou a menos no limiar, na última situação


def _run(seed):
    """Uma amostra em todas as situações: [real, medida, real dentro do intervalo, marcas, objetos] de cada uma."""
    sample, truths, rows, offsets = Sample(seed), {}, [], [np.nan] * len(OFFSETS)
    for stage in range(len(STAGES)):
        done = reconstruct(sample, stage)
        if done is None:
            rows.append([np.nan] * 5)
            continue
        result, volume, to_result = done
        area = analysed_area(sample, result, to_result)
        key = area.tobytes()
        if key not in truths:
            truths[key] = sample.truth(area)
        truth, summary = truths[key], result.summary()
        low, high = summary['interval']
        rows.append([truth, summary['porosity'], low <= truth <= high, len(result.marks), summary['count']])
        if stage == len(STAGES) - 1:
            middle = result.settings.threshold
            offsets = [analyse(volume, result.thickness, (PIXEL, PIXEL), Settings(middle + o)).summary()['porosity'] / truth - 1
                       for o in OFFSETS]
    return rows, offsets


def study(quantity=12):
    """
    Returns:
        array (situação, amostra, [real, medida, real dentro do intervalo, marcas, objetos]) e
        array (amostra, OFFSETS) com o erro da porosidade ao errar o limiar
    """
    rows, offsets = zip(*parallel(_run, range(quantity)))
    return np.array(rows, float).swapaxes(0, 1), np.array(offsets, float)


if __name__ == '__main__':
    data, offsets = study(int(sys.argv[1]) if len(sys.argv) > 1 else 12)
    if len(sys.argv) > 2:       # Para reliability_figures.py não repetir as contas
        np.savez(sys.argv[2], data=data, offsets=offsets)
    rows = []
    for name, found in zip(STAGES, data):
        ok = found[~np.isnan(found[:, 0])]
        error = ok[:, 1] / ok[:, 0] - 1
        rows.append([name, len(ok), f"{100 * ok[:, 0].mean():.2f}%", f"{100 * ok[:, 1].mean():.2f}%", percent(error.mean()),
                     f"{percent(error.min())} a {percent(error.max())}", f"{int(ok[:, 2].sum())} de {len(ok)}",
                     f"{ok[:, 3].min():g} a {ok[:, 3].max():g}"])
    table("Seccionamento completo simulado", ['Situação', 'Amostras medidas', 'Porosidade real', 'Medida', 'Erro médio', 'Faixa',
                                               'Real dentro do intervalo de 95%', f'Indentações achadas (de {len(MARKS) * LAYERS})'], rows)
    table("Processo completo, com o limiar deslocado", ['Tons'] + [f"{o:+d}" for o in OFFSETS],
          [["Erro médio"] + [percent(v) for v in np.nanmean(offsets, axis=0)]])
