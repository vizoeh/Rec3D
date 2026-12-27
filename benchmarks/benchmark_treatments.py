"""
Tempo das etapas de tratamento, por mudança na lista, e quanto cada uma muda a área escura.

    python benchmarks/benchmark_treatments.py PASTA_DO_STACK [LIMIAR]

As fotos da pasta não são alteradas: o trabalho é feito em uma cópia, em escala de cinza.
"""
import statistics
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np  # noqa: E402

import photos  # noqa: E402
from alignment import read_gray8  # noqa: E402
from treatments import KINDS, Recipe, apply_recipe, new_step  # noqa: E402

REPEAT = 3


def main():
    if len(sys.argv) not in (2, 3):
        sys.exit(__doc__)
    limit = int(sys.argv[2]) if len(sys.argv) == 3 else 90
    with tempfile.TemporaryDirectory() as folder:
        base, target = Path(folder, 'base'), Path(folder, 'pronta')
        base.mkdir(), target.mkdir()
        for file in photos.list_photos(sys.argv[1]):
            photos.write(base / f'{file.stem}.png', read_gray8(file))
        photos.flush()
        names = Recipe([], base).names

        def run(steps, before=None):
            times = []
            for _ in range(REPEAT):
                if before is not None:
                    apply_recipe(before, target)
                    photos.flush()
                start = time.perf_counter()
                apply_recipe(Recipe(steps, base), target, before)
                times.append(time.perf_counter() - start)
            photos.flush()
            dark = [float(np.mean(photos.read(target / n) < limit)) * 100 for n in names]
            return statistics.median(times), statistics.mean(dark)

        print(f"{len(names)} fotos, limiar {limit}")
        print(f"{'Sem tratamento':32}{'':>10}{run([])[1]:9.3f}% escuro")
        for kind, info in KINDS.items():
            seconds, dark = run([new_step(kind, reference=names[0])])
            print(f"{info.name:32}{seconds:8.2f} s{dark:9.3f}% escuro")

        steps = [new_step('light'), new_step('scratches'), new_step('specks')]
        print(f"{'Três etapas, todas as fotos':32}{run(steps)[0]:8.2f} s")
        added = run([*steps, new_step('blur')], Recipe(steps, base))[0]
        print(f"{'Mais uma etapa no fim':32}{added:8.2f} s")
        single = run([{**steps[0], 'off': [names[0]]}, *steps[1:]], Recipe(steps, base))[0]
        print(f"{'Desligar uma, só em uma foto':32}{single:8.2f} s")


if __name__ == '__main__':
    main()
