"""
Efeito e tempo da correção de ampliação no alinhamento.

    python benchmarks/benchmark_alignment.py PASTA_COM_IMAGENS LIMIAR

As fotos não são alteradas: tudo roda em cópias temporárias. Os poros são medidos com pixel e
espessura iguais a 1, na área comum aos dois alinhamentos.
"""
import shutil
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import numpy as np

import photos
from alignment import (_compose, apply_alignment, common_area, compute_alignment, fit_from, matrix_of, read_gray8,
                       without_zoom)
from pores import Settings, analyse


def seconds(task, repeat=3):
    times = []
    for _ in range(repeat):
        start = time.perf_counter()
        result = task()
        times.append(time.perf_counter() - start)
    return result, statistics.median(times)


def measure(alignment, folder, crop, threshold):
    """Porosidade e volume médio dos poros, em px, depois de alinhar uma cópia das fotos."""
    copy = Path(tempfile.mkdtemp()) / 'stack'
    shutil.copytree(folder, copy)
    try:
        alignment.files = [copy / f.name for f in alignment.files]
        apply_alignment(alignment, crop)
        volume = np.stack([read_gray8(f) for f in alignment.files])
        photos.flush()
    finally:
        shutil.rmtree(copy.parent)
    return analyse(volume, np.ones(len(volume)), (1, 1), Settings(threshold=threshold)).summary()


def main(folder, threshold):
    result, total = seconds(lambda: compute_alignment(folder), 1)
    fixed, extra = seconds(lambda: without_zoom(result))
    print(f'Calcular o alinhamento: {total:.2f} s. Refazer sem a ampliação: {extra:.3f} s')
    first, second = result.files[:2]
    near = _compose(matrix_of((12, -9, 0.4, 1), result.size), result.matrices[1])
    found, fit = seconds(lambda: fit_from(first, second, result.matrices[0], near))
    print(f'Encaixar a partir daqui: {fit:.2f} s, {found[1]} regiões')
    print('| Foto | Ampliação medida | Erro com a correção | Erro sem ela |')
    print('|---|---|---|---|')
    for i, file in enumerate(result.files):
        if result.matrices[i] is not None:
            print(f'| {file.name} | {result.zooms[i]:.2%} | {result.errors[i]:.1f} px | {fixed.errors[i]:.1f} px |')

    areas = [np.array(common_area(a)) for a in (result, fixed)]
    x, y = np.max([a[:2] for a in areas], axis=0)
    right, bottom = np.min([a[:2] + a[2:] for a in areas], axis=0)
    crop = tuple(int(v) for v in (x, y, right - x, bottom - y))
    for name, alignment in (('com', result), ('sem', fixed)):
        s = measure(alignment, folder, crop, threshold)
        print(f"{name} a correção: porosidade {s['porosity']:.4%}, {s['count']} poros, volume médio {s['mean_volume']:.1f}")


if __name__ == '__main__':
    main(Path(sys.argv[1]), int(sys.argv[2]))
