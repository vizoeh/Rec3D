"""
Mede o Rec3D pelas mesmas funções que a interface chama.

    python benchmarks/benchmark.py --stack PASTA_COM_IMAGENS [--csv profundidades.csv] [--fator 10]

Para comparar com outra versão, aponte --code para uma cópia dela:

    git worktree add ../rec3d-antigo 48c3d67
    python benchmarks/benchmark.py --code ../rec3d-antigo --stack ... --voxels 1000 4000

As imagens originais não são alteradas: os filtros rodam em uma cópia temporária.
"""
import argparse
import contextlib
import io
import shutil
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
parser.add_argument('--code', type=Path, default=ROOT, help='pasta com o main.py a medir')
parser.add_argument('--stack', type=Path, default=ROOT / 'example_stack')
parser.add_argument('--csv', type=Path, help='profundidades; sem ele, usa espaçamento uniforme')
parser.add_argument('--fator', type=float, default=10)
parser.add_argument('--voxels', type=int, nargs='+', default=[2_000_000],
                    help='valores do campo Limite (faces na versão atual, voxels na 48c3d67)')
parser.add_argument('--repeticoes', type=int, default=5)
args = parser.parse_args()

sys.path.insert(0, str(args.code.resolve()))

import cv2
from PySide6.QtWidgets import QApplication

import image_processing as ip
import main
from depth_processing import calculate, load_csv_data

try:
    import alignment
    import project
except ImportError:  # Versões anteriores ao alinhamento
    alignment = project = None
try:
    import photos
except ImportError:  # Versões que gravavam antes de continuar
    photos = None


def flush():
    if photos:
        photos.flush()


def measure(name, run, setup=lambda: None, repeat=args.repeticoes):
    times = []
    for _ in range(repeat):
        setup()
        with contextlib.redirect_stdout(io.StringIO()):
            start = time.perf_counter()
            run()
            times.append(time.perf_counter() - start)
    print(f'| {name} | {statistics.median(times):.3f} s | {min(times):.3f} a {max(times):.3f} s |', flush=True)


def main_benchmark(work):
    files = sorted(f for f in args.stack.iterdir()
                   if f.suffix.lower() in {'.png', '.jpg', '.jpeg', '.bmp', '.tif', '.tiff'})
    height, width = cv2.imread(str(files[0])).shape[:2]
    print(f'{len(files)} imagens de {width} x {height} px\n')
    print('| Operação | Mediana | Faixa |\n|---|---|---|')

    def fresh():
        flush()
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir()
        for f in files:
            shutil.copy2(f, work / f.name)

    def opened():       # Como na janela: a lista de miniaturas já leu as fotos
        fresh()
        if photos:
            photos.for_each(photos.list_photos(work), photos.read)

    def four():
        ip.apply_grayscale(work)
        ip.apply_blur(work, 3)
        ip.apply_inversion(work)
        ip.apply_downsampling(work, 0.5)

    def four_and_write():
        four()
        flush()

    measure('Equalização', lambda: ip.run_stack_equalization(work, work / files[0].name), opened)
    measure('Escala de cinza', lambda: ip.apply_grayscale(work), opened)
    measure('Inversão', lambda: ip.apply_inversion(work), opened)
    measure('Desfoque 3 px', lambda: ip.apply_blur(work, 3), opened)
    measure('Downsampling 50%', lambda: ip.apply_downsampling(work, 0.5), opened)
    measure('Recorte central', lambda: ip.apply_crop(work, width // 4, height // 4, width // 2, height // 2), opened)

    measure('Quatro tratamentos seguidos', four, opened)
    measure('Quatro tratamentos, até a última gravação', four_and_write, opened)

    if alignment:
        fresh()
        measure('Calcular o alinhamento', lambda: alignment.compute_alignment(work))
        result = alignment.compute_alignment(work)
        crop = alignment.common_area(result)
        measure('Gravar o alinhamento', lambda: alignment.apply_alignment(result, crop), fresh)
        fresh()
        backup, package = work.parent / 'backup', work.parent / 'teste.rec3d'
        backup.mkdir(exist_ok=True)
        measure('Salvar o projeto', lambda: project.save_project(package, {}, work, backup))
        measure('Abrir o projeto (só as fotos)', lambda: project.load_project(package, work, backup))

    depths = load_csv_data(args.csv) if args.csv else {}
    values = [depths.get(f.name, i) for i, f in enumerate(files)]

    app = QApplication.instance() or QApplication(['benchmark'])
    widget = main.VolumeWidget()
    widget.resize(1000, 700)
    widget.show()
    app.processEvents()
    renders = []
    widget.plotter.render_window.AddObserver('EndEvent', lambda *_: renders.append(1))

    fresh()
    widget.path = work
    widget.memory = calculate(values, 'centerAvg', args.fator)
    measure('Carregar o stack', widget.reload_volume, opened)

    position = [90]

    def step():
        position[0] -= 1
        widget.update_range((0, position[0]), 'x')

    labels = {'none': 'sem interpolação', 'adaptive': 'linear', 'cubic': 'cúbica'}
    for mode, label in labels.items():
        widget.manager.interpolation_mode = mode
        renders.clear()
        measure(f'Passo do slider, {label}', step)
    print(f'| Desenhos por passo do slider | {len(renders) // args.repeticoes} | |')

    widget.manager.interpolation_mode = 'none'
    widget.cut_ranges['x'] = (0, 100)
    ip.apply_grayscale(work)
    with contextlib.redirect_stdout(io.StringIO()):
        widget.reload_volume()
    widget.voxel_threshold = 128
    widget.visualization_mode = 'voxels'
    builder = getattr(widget, 'voxel_builder', None)

    def voxels():
        widget.update_voxel_view()
        if builder:
            builder.wait(app.processEvents)

    for resolution in (1, 2):
        widget.voxel_resolution = resolution
        for limit in args.voxels:
            widget.voxel_limit = limit
            measure(f'Voxels de {resolution} px, limite {limit:,}', voxels,
                    repeat=1 if args.code.resolve() != ROOT else args.repeticoes)
            if builder:
                measure('  prévia durante o arraste', widget.update_voxel_view)
                builder.wait(app.processEvents)
            print(f'|   resultado | {widget.voxel_info_label.text()} | |')


with tempfile.TemporaryDirectory() as folder:
    main_benchmark(Path(folder) / 'stack')
