"""
Tempo da medição de poros e das exportações.

    python benchmarks/benchmark_pores.py PASTA_DO_STACK [LIMIAR] [REPETICOES_DAS_FOTOS]

As fotos são lidas em escala de cinza e nada é gravado na pasta delas. O terceiro número
repete as fotos para simular um volume maior.
"""
import statistics
import sys
import tempfile
import time
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from exporting import (label_pages, pore_mesh, slice_pages, solid_mesh, uniform_slices, write_mesh,  # noqa: E402
                       write_tiff)
from pores import Settings, analyse  # noqa: E402
from voxel_processing import build_voxel_surface  # noqa: E402


def timed(run, repeat=3):
    times = []
    for _ in range(repeat):
        start = time.perf_counter()
        result = run()
        times.append(time.perf_counter() - start)
    return result, statistics.median(times)


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    folder = Path(sys.argv[1])
    threshold = int(sys.argv[2]) if len(sys.argv) > 2 else 90
    copies = int(sys.argv[3]) if len(sys.argv) > 3 else 1
    # imdecode: no Windows, imread não abre caminhos com acento
    photos = [cv2.imdecode(np.fromfile(f, np.uint8), cv2.IMREAD_GRAYSCALE) for f in sorted(folder.glob('*.png'))]
    volume = np.stack(photos * copies)
    thickness = np.ones(len(volume))
    pixel, settings = (0.585, 0.585), Settings(threshold=threshold)

    result, seconds = timed(lambda: analyse(volume, thickness, pixel, settings))
    print(f"{volume.shape[0]} fotos de {volume.shape[2]} x {volume.shape[1]} px, {len(result)} poros")
    rows = [("Medir", seconds)]
    # Limiar próprio em todas as fotos: o pior caso
    levels = np.full(len(volume), threshold) + np.arange(len(volume)) % 2
    own = Settings(threshold=threshold, own=dict(enumerate(levels.tolist())))
    rows.append(("Medir, limiar por foto", timed(lambda: analyse(volume, thickness, pixel, own))[1]))
    split = Settings(threshold=threshold, split=0.7)
    rows.append(("Medir e separar os encostados", timed(lambda: analyse(volume, thickness, pixel, split), 1)[1]))
    light = Settings(band=(threshold, 255), split=0.7)     # O pior caso: quase toda a foto é uma fase
    rows.append(("O mesmo, na fase clara", timed(lambda: analyse(volume, thickness, pixel, light), 1)[1]))
    edges, box = np.arange(len(volume) + 1.0), ((0, len(volume)), (0, volume.shape[1]), (0, volume.shape[2]))
    for name, level in (("Malha de voxels", threshold), ("Malha de voxels, limiar por foto", levels)):
        rows.append((name, timed(lambda: build_voxel_surface(volume, edges, box, level, 2, merge=True))[1]))
    rows.append(("Resumo depois de ignorar um poro", timed(lambda: result.summary([1]))[1]))
    with tempfile.TemporaryDirectory() as temp:
        temp = Path(temp)
        count = len(uniform_slices(thickness, 1)[0])
        shape = volume.shape[1:]
        for name, run in (
            ("Exportar volume (TIFF)", lambda: write_tiff(
                temp / 'v.tif', slice_pages(volume, thickness, 1), count, shape, np.uint8, pixel, 1, 'μm')),
            ("Exportar mapa dos poros (TIFF)", lambda: write_tiff(
                temp / 'm.tif', label_pages(result, 1), count, shape, np.uint16, pixel, 1, 'μm')),
            ("Exportar malha dos poros (STL)", lambda: write_mesh(temp / 'p.stl', pore_mesh(result)[0])),
            ("Exportar malha do material (STL)", lambda: write_mesh(temp / 's.stl', solid_mesh(
                volume, thickness, pixel, ((0, len(volume)), (0, shape[0]), (0, shape[1])), threshold, 2)[0])),
        ):
            rows.append((name, timed(run)[1]))
    for name, seconds in rows:
        print(f"{name:36} {seconds:7.2f} s")


if __name__ == '__main__':
    main()
