"""
Estudo de confiabilidade: quanto as medições do Rec3D erram em materiais de resultado conhecido.

Uso: python benchmarks/reliability_study.py [parte ...]     (sem nada, roda todas)

As partes não dependem umas das outras. Os números de docs/testes-de-confiabilidade.md saem daqui.
Os testes rápidos, que só dizem passou ou não passou, estão em tests/test_known_results.py.
"""
import contextlib
import os
import sys
import tempfile
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

os.environ.setdefault('QT_API', 'pyside6')
ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / 'tests')]

import cv2
import numpy as np
from scipy import ndimage

import alignment
import photos
from depth_processing import thicknesses
from image_processing import apply_blur, apply_downsampling, run_stack_equalization
from known_shapes import (DARK, LIGHT, SHAPES, boolean_spheres, camera, irregular_positions, photographs)
from pores import SAMPLING_ERROR, Settings, analyse, reliability

EVERYTHING = dict(skip_marks=False, skip_outside=False)
STRATEGIES = {'troughNext': 'Até a seguinte', 'centerAvg': 'Média central', 'troughPrevious': 'Até a anterior'}


def parallel(task, items):
    with ProcessPoolExecutor(4, initializer=cv2.setNumThreads, initargs=(1,)) as pool:
        return list(pool.map(task, items))


def table(title, header, rows):
    print(f"\n### {title}\n\n| {' | '.join(header)} |\n|{'---|' * len(header)}")
    for row in rows:
        print('| ' + ' | '.join(str(v) for v in row) + ' |', flush=True)


def percent(value, digits=1):
    return f"{100 * value:+.{digits}f}%"


# 1. Volume de formas exatas, com os três modos de altura

def _shape_errors(item):
    name, count, spread, seed = item
    shape = SHAPES[name]()
    rng = np.random.default_rng(seed)
    positions = irregular_positions(shape.height, count, rng, spread)
    volume = photographs(shape, positions, pixel=0.5)
    errors = []
    for strategy in STRATEGIES:
        result = analyse(volume, thicknesses(positions, strategy), (0.5, 0.5), Settings(min_voxels=1, **EVERYTHING))
        errors.append(result.pores['volume'].sum() / shape.volume - 1)
    return errors


def shapes():
    for spread, label in ((0, "passos iguais"), (0.6, "passos irregulares, variando até 60%")):
        rows = []
        for name in SHAPES:
            row = [name]
            for count in (12, 30, 80):
                errors = np.array(parallel(_shape_errors, [(name, count, spread, s) for s in range(24 if spread else 1)]))
                row += [f"{100 * np.abs(errors[:, k]).max():.1f}%" for k in range(3)]
            rows.append(row)
        table(f"Maior erro no volume, {label}", ['Forma'] + [f"{n} fotos, {s}" for n in (12, 30, 80) for s in STRATEGIES.values()], rows)


# 2. Erro no volume de objetos irregulares, contra a tabela de fatias do programa

def _blob(seed):
    """Objeto irregular: um pedaço de campo aleatório suavizado. Devolve a área de cada plano."""
    rng = np.random.default_rng(seed)
    field = ndimage.gaussian_filter(rng.standard_normal((90, 90, 90)), rng.uniform(4, 9, 3))
    label, count = ndimage.label(field > np.quantile(field, 0.85))
    edge = np.unique(np.concatenate([np.moveaxis(label, a, 0)[k].ravel() for a in range(3) for k in (0, -1)]))
    size = np.bincount(label.ravel(), minlength=count + 1)
    size[0] = 0
    size[edge] = 0          # Cortado pela borda
    if size.max() < 1500:
        return None
    areas = np.count_nonzero(label == size.argmax(), axis=(1, 2)).astype(float)
    return areas[np.flatnonzero(areas)[0]:np.flatnonzero(areas)[-1] + 1]


def _slice_errors(profiles, rng, cuts=400):
    """{fatias em que o objeto aparece: erros no volume}, com passo e posição ao acaso."""
    errors = defaultdict(list)
    for areas in profiles:
        height, volume = len(areas), areas.sum()
        for step in height / rng.uniform(0.8, 7, cuts):
            planes = np.arange(rng.uniform(0, step), height, step)
            if len(planes):
                errors[min(len(planes), 6)].append(areas[planes.astype(int)].sum() * step / volume - 1)
    return errors


def slices():
    rng = np.random.default_rng(5)
    z = (np.arange(200) + 0.5) / 100 - 1
    ball = _slice_errors([1 - z * z] * 300, rng)
    blobs = [b for b in parallel(_blob, range(700)) if b is not None]
    irregular = _slice_errors(blobs, rng)
    cone_ = _slice_errors([np.arange(1, 201)[::-1] ** 2.0] * 300, rng)
    rows = []
    for n in range(1, 7):
        promised = SAMPLING_ERROR.get(min(n, 5))
        rows.append([f"{n}" if n < 6 else "6 ou mais", f"{100 * promised:.0f}%" if promised else "sem estimativa",
                     *(f"{100 * np.quantile(np.abs(e[n]), 0.95):.0f}%" for e in (ball, irregular, cone_))])
    table(f"Erro no volume em 95% dos casos ({len(blobs)} objetos irregulares)",
          ['Fatias', 'Prometido', 'Esfera', 'Objeto irregular', 'Cone'], rows)


# 3. O intervalo de 95% contém a porosidade verdadeira?

def lognormal(rng, n):
    return np.minimum(rng.lognormal(np.log(3), 0.5, n), 15)


SCENES = {
    'Poros pequenos, 5%': dict(porosity=.05, radius=3),
    'Poros pequenos, 1%': dict(porosity=.01, radius=3),
    'Poros pequenos, 0,2%': dict(porosity=.002, radius=3),
    'Tamanhos variados, 3%': dict(porosity=.03, radius=lognormal),
    'Poucos poros grandes, 5%': dict(porosity=.05, radius=15),
    'Em grupos, cerca de 3%': dict(porosity=.03, radius=3, clusters=(15, 10)),
    'Em grupos grandes, cerca de 3%': dict(porosity=.03, radius=3, clusters=(30, 25)),
}


def _interval(item):
    name, seed = item
    scene = SCENES[name]
    rng = np.random.default_rng([seed, list(SCENES).index(name)])
    positions = np.arange(10) * 2.0
    volume = boolean_spheres(rng, size=200, positions=positions, **scene)
    result = analyse(volume, np.full(10, 2.0), (1, 1), Settings(min_voxels=1, **EVERYTHING))
    summary = result.summary()
    return (summary['porosity'], *(summary['interval'] or (np.nan, np.nan)), reliability(result, summary)['porosity'])


def interval():
    rows = []
    trials = 400
    for name, scene in SCENES.items():
        found = parallel(_interval, [(name, s) for s in range(trials)])
        porosity, low, high = np.array([f[:3] for f in found]).T
        truth = porosity.mean() if 'clusters' in scene else scene['porosity']
        inside = (low <= truth) & (truth <= high)
        good = np.array([f[3] == 'good' for f in found])
        rows.append([name, f"{100 * truth:.2f}%", f"{100 * porosity.mean():.2f}%", f"{100 * inside.mean():.0f}%",
                     f"{100 * (high < truth).mean():.0f}%", f"{100 * (low > truth).mean():.0f}%", f"{100 * good.mean():.0f}%",
                     f"{100 * inside[good].mean():.0f}%" if good.sum() >= 20 else "poucos casos"])
    table(f"Intervalo de 95% ({trials} amostras de cada material)",
          ['Material', 'Porosidade real', 'Média medida', 'Contém o valor real', 'Todo abaixo', 'Todo acima',
           'Marcado confiável', 'Contém, entre os confiáveis'], rows)


# 4. Foto desfocada e limiar: a partir de que tamanho um poro é medido certo?

def focus():
    rows = []
    size, rng = 60, np.random.default_rng(8)
    for diameter in (3, 5, 8, 12, 20, 40):
        row = [f"{diameter} px"]
        for blur in (0.7, 1.5, 3):
            for threshold in (80, 110, 140):
                areas = []
                for seed in range(30):
                    cx, cy = size / 2 + rng.random(2)
                    y, x = (np.mgrid[:size * 4, :size * 4] + .5) / 4       # 4 x 4 pontos por px
                    disc = np.where((x - cx) ** 2 + (y - cy) ** 2 < diameter ** 2 / 4, DARK, LIGHT).astype(np.uint8)
                    photo = cv2.resize(disc, (size, size), interpolation=cv2.INTER_AREA)[None]
                    volume = camera(photo, blur, 6, seed)
                    pores = analyse(volume, [1], (1, 1), Settings(threshold, min_voxels=3, **EVERYTHING)).pores
                    areas.append(pores['volume'].sum())
                row.append(percent(np.mean(areas) / (np.pi * diameter ** 2 / 4) - 1, 0))
        rows.append(row)
    table("Erro na área de um poro redondo (poro 20, metal 200: o meio é 110)",
          ['Diâmetro'] + [f"desfoque {b} px, limiar {t}" for b in ('0,7', '1,5', '3') for t in (80, 110, 140)], rows)


# 5. O que cada tratamento faz com a porosidade

FINE = 4        # Pontos por px, em cada direção, antes de a câmera juntar


def _photo(fine, matrix=None):
    """Foto de um corte desenhado com FINE x FINE pontos por px, com a amostra deslocada antes."""
    if matrix is not None:
        fine = cv2.warpAffine(fine, matrix, fine.shape[::-1], flags=cv2.INTER_NEAREST, borderValue=LIGHT)
    return cv2.resize(fine, None, fx=1 / FINE, fy=1 / FINE, interpolation=cv2.INTER_AREA)


def _treated(item):
    seed, radius, treatment = item
    side, layers = 360, 8
    clean = boolean_spheres(np.random.default_rng(seed), .05, radius * FINE, side * FINE, np.arange(layers) * 2.0 * FINE)
    truth, pixel, moves = np.mean(clean == DARK), 1.0, [None] * layers
    if treatment.startswith('Alinhar'):
        zoom = 1.016 if 'ampliação' in treatment else 1
        moves = [cv2.getRotationMatrix2D((side * FINE / 2,) * 2, 3 * (i % 3 - 1), zoom if i == 1 else 1) for i in range(layers)]
    volume = camera(np.stack([_photo(c, m) for c, m in zip(clean, moves)]), 1.0, 12, seed)
    with tempfile.TemporaryDirectory() as folder:
        for i, photo in enumerate(volume):
            cv2.imwrite(f'{folder}/{i:02}.png', photo)
        if treatment.startswith('Mediana'):
            apply_blur(folder, int(treatment.split()[1]))
        elif treatment.startswith('Reduzir'):
            factor = int(treatment.split()[2][:-1]) / 100
            apply_downsampling(folder, factor)
            pixel = 1 / factor
        elif treatment == 'Equalizar':
            with contextlib.redirect_stdout(None):
                run_stack_equalization(folder, f'{folder}/00.png')
        elif treatment.startswith('Alinhar'):
            back = []
            for move in moves:      # O movimento contrário, em px da foto
                back.append(_to_photo_pixels(alignment._invert(move)))
            files = alignment.list_images(folder)
            alignment.apply_alignment(alignment.Alignment(files, (side, side), 0, back, [], []), (20, 20, 320, 320))
            truth = np.mean(clean[:, 20 * FINE:340 * FINE, 20 * FINE:340 * FINE] == DARK)
        photos.flush()
        volume = np.stack([cv2.imread(str(f), cv2.IMREAD_UNCHANGED) for f in alignment.list_images(folder)])
    thickness = np.full(layers, 2.0)
    result = analyse(volume, thickness, (pixel, pixel), Settings(110, min_voxels=1, **EVERYTHING))
    # O tamanho mínimo fica nos 20 px padrão do programa
    density = analyse(volume, thickness, (pixel, pixel), Settings(110, min_voxels=20, **EVERYTHING)).summary()['density']
    return result.summary()['porosity'] / truth - 1, density


def _to_photo_pixels(matrix):
    """A mesma transformação, dos pontos do desenho fino para os px da foto (centro do primeiro px = 0)."""
    half = (FINE - 1) / 2
    linear = matrix[:, :2]
    return np.column_stack([linear, (linear @ (half, half) + matrix[:, 2] - half) / FINE])


def treatments():
    names = ['Nenhum', 'Mediana 3', 'Mediana 5', 'Mediana 9', 'Equalizar', 'Reduzir a 50%', 'Reduzir a 25%',
             'Alinhar (giros de 3°)', 'Alinhar (giros e ampliação de 1,6%)']
    radii = (2.5, 5, 12)
    items = [(s, r, n) for n in names for r in radii for s in range(8)]
    found = np.array(parallel(_treated, items)).reshape(len(names), len(radii), 8, 2)
    base = found[0, :, :, 1].mean(axis=1)
    rows = [[n, *(v for k in range(3) for v in (percent(found[i, k, :, 0].mean()), percent(found[i, k, :, 1].mean() / base[k] - 1, 0)))]
            for i, n in enumerate(names)]
    table("Mudança com cada tratamento (raio dos poros em px)",
          ['Tratamento'] + [f"raio {str(r).replace('.', ',')}: {w}" for r in radii for w in ('porosidade', 'poros por volume')], rows)


# 6. Poros comuns confundidos com indentações

def _marks(item):
    kind, seed = item
    rng = np.random.default_rng(seed)
    if kind == 'spheres':
        volume = boolean_spheres(rng, .05, 20, 400, np.arange(8) * 4.0)
    elif kind == 'irregular':
        field = ndimage.gaussian_filter(rng.standard_normal((12, 400, 400)), (2.5, 9, 9))[2:10]
        volume = np.where(field > np.quantile(field, .95), DARK, LIGHT).astype(np.uint8)
    else:           # Poros angulosos: polígonos de 4 a 7 lados que atravessam 3 fotos
        volume = np.full((8, 400, 400), LIGHT, np.uint8)
        for _ in range(25):
            sides, radius = rng.integers(4, 8), rng.uniform(10, 25)
            angles = np.sort(rng.uniform(0, 2 * np.pi, sides))
            points = rng.uniform(30, 370, 2) + radius * np.stack([np.cos(angles), np.sin(angles)], 1)
            start = rng.integers(0, 6)
            for k in range(start, start + 3):
                cv2.fillPoly(volume[k], [points.round().astype(np.int32)], DARK)
    volume = camera(volume, 1, 6, seed)
    truth = analyse(volume, np.ones(8), (1, 1), Settings(110, **EVERYTHING)).summary()
    result = analyse(volume, np.ones(8), (1, 1), Settings(110))
    return len(result.marks) > 0, result.summary()['porosity'] / truth['porosity'] - 1


def marks():
    rows = []
    for kind, name in (('spheres', "Esferas"), ('irregular', "Irregulares, suaves"), ('polygons', "Angulosos (4 a 7 lados)")):
        found = np.array(parallel(_marks, [(kind, s) for s in range(100)]), float)
        rows.append([name, f"{100 * found[:, 0].mean():.0f}%", percent(found[:, 1].mean()), percent(found[:, 1].min())])
    table("Amostras sem nenhuma indentação, com a exclusão automática ligada",
          ['Poros', 'Amostras com indentação falsa', 'Mudança média na porosidade', 'Pior caso'], rows)


# 7. Passos de polimento medidos por indentação Vickers

def vickers():
    rows, rng = [], np.random.default_rng(4)
    pixel, count = 0.585, 10
    for step in (0.4, 1, 3, 10):
        depth = 5 + step * np.arange(count)[::-1]
        true = depth * 2 * np.sqrt(2) * np.tan(np.radians(68)) / pixel          # Diagonal em px
        row = [f"{step:g} μm".replace('.', ',')]
        for error in (0.5, 1, 2):
            read = true + rng.normal(0, error, (20000, 2, count))               # Duas diagonais por foto
            found = -np.diff(read.sum(axis=1) * pixel / 14, axis=1)
            total = found.sum(axis=1) / (step * (count - 1)) - 1
            row += [f"{100 * np.quantile(np.abs(found / step - 1), .95):.0f}%", f"{100 * (found <= 0).mean():.0f}%",
                    f"{100 * np.quantile(np.abs(total), .95):.0f}%"]
        rows.append(row)
    table("Erro nos passos (95% dos casos), 0,585 μm/px, 10 fotos, duas diagonais por foto",
          ['Passo real'] + [f"leitura ± {e} px: {w}" for e in ('0,5', '1', '2') for w in ('cada passo', 'passos invertidos', 'altura total')], rows)


# 8. Alinhamento: movimento conhecido aplicado a fotos de verdade

SIZE = 1000, 750


def _window(photo, dx=0, dy=0, angle=0, zoom=1.0, seed=0):
    """Um pedaço da foto como se a amostra tivesse se movido, e a matriz que o leva de volta."""
    h, w = photo.shape
    centre = w / 2, h / 2
    matrix = cv2.getRotationMatrix2D(centre, angle, zoom)
    matrix[:, 2] += (SIZE[0] / 2 - centre[0] + dx, SIZE[1] / 2 - centre[1] + dy)
    start = np.array([[1, 0, SIZE[0] / 2 - centre[0]], [0, 1, SIZE[1] / 2 - centre[1]]], float)
    image = cv2.warpAffine(photo, matrix, SIZE, flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REFLECT).astype(float)
    if seed:            # Outra iluminação e ruído novo
        image = image * 0.85 + 15 + np.random.default_rng(seed).normal(0, 6, image.shape)
    return np.clip(image, 0, 255).astype(np.uint8), alignment._compose(start, alignment._invert(matrix))


def _align(images):
    with tempfile.TemporaryDirectory() as folder:
        for i, image in enumerate(images):
            cv2.imwrite(f'{folder}/{i:02}.png', image)
        return alignment.compute_alignment(folder)


def _corners(found, expected):
    corners = np.array([[0, 0], [SIZE[0], 0], [0, SIZE[1]], SIZE], float)
    return float(np.hypot(*(alignment._apply(found, corners) - alignment._apply(expected, corners)).T).max())


def _movement(item):
    path, move, seed = item
    photo = cv2.imread(path, cv2.IMREAD_GRAYSCALE)
    moved, back = _window(photo, seed=seed + 1, **move)
    result = _align([_window(photo)[0], moved])
    return None if result.failed else _corners(result.matrices[1], back)


def _strangers(item):
    """Pedaços sem nada em comum: nenhum encaixe é certo."""
    first, second = item
    a, b = (cv2.imread(p, cv2.IMREAD_GRAYSCALE) for p in (first, second))
    if first == second:         # Metades opostas da mesma foto: mesma textura, lugares diferentes
        a, b = a[:750, :1000], a[-750:, -1000:]
    else:
        a, b = _window(a)[0], _window(b)[0]
    return bool(_align([a, b]).failed)


def align():
    folder = os.environ.get('REC3D_FOTOS')
    if not folder:
        print("\nalign: indique uma pasta com fotos de 2048 x 1536 ou mais na variável REC3D_FOTOS")
        return
    paths = [str(p) for p in alignment.list_images(folder)]
    moves = [('Giro de 5°', dict(angle=5)), ('Giro de 12°', dict(angle=12)), ('Giro de 15°', dict(angle=15)),
             ('Giro de 18°', dict(angle=18)), ('Giro de 30°', dict(angle=30)), ('Giro de 90°', dict(angle=90)),
             ('Deslocamento de 30%', dict(dx=300)), ('Deslocamento de 60%', dict(dx=600)),
             ('Ampliação 1,6% maior', dict(zoom=1.016)), ('Ampliação 5% maior', dict(zoom=1.05)),
             ('Ampliação 10% maior', dict(zoom=1.10)), ('Ampliação 25% maior', dict(zoom=1.25)),
             ('Tudo junto: 8°, 15% e 1,6%', dict(angle=8, dx=150, dy=-60, zoom=1.016))]
    found = parallel(_movement, [(p, m, i) for _, m in moves for i, p in enumerate(paths)])
    rows = []
    for k, (name, _) in enumerate(moves):
        errors = found[k * len(paths):(k + 1) * len(paths)]
        good = [e for e in errors if e is not None]
        rows.append([name, f"{sum(e < 3 for e in good)} de {len(paths)}", f"{sum(e is None for e in errors)}",
                     f"{sum(e >= 3 for e in good)}", f"{np.median(good):.2f} px" if good else "-", f"{max(good):.2f} px" if good else "-"])
    table("Movimento conhecido em fotos reais (erro no pior canto)",
          ['Movimento', 'Certas', 'Recusadas', 'Erradas sem aviso (3 px ou mais)', 'Erro mediano', 'Maior erro'], rows)
    # O nome até o primeiro _ diz a amostra: duas camadas da mesma amostra encaixam de verdade
    pairs = [(a, b) for i, a in enumerate(paths) for b in paths[i:]
             if a == b or Path(a).name.split('_')[0] != Path(b).name.split('_')[0]]
    refused = parallel(_strangers, pairs)
    print(f"\nPares de fotos sem nada em comum: {sum(refused)} de {len(pairs)} recusados")


# 9. O alinhamento endireita um poro que é mesmo inclinado?

def _tilted(item):
    scene, seed = item
    rng = np.random.default_rng(seed)
    layers, size, shift, z_step = 10, 700, 6.0, 6.0       # Inclinado 45°: anda 6 px a cada 6 px de altura
    y, x = np.mgrid[:size, :size]
    if scene == 'mixed':        # Esferas ao acaso: o resto do material não tem direção
        volume = boolean_spheres(rng, .12, 14, size, np.arange(layers) * z_step)
    else:                       # Tudo inclinado no mesmo sentido, como grãos colunares
        volume = np.full((layers, size, size), LIGHT, np.uint8)
        centres, radii = rng.uniform(-60, size, (110, 2)), rng.uniform(6, 16, 110)
        for k in range(layers):
            for (cx, cy), r in zip(centres, radii):
                cv2.circle(volume[k], (round(cx + k * shift), round(cy)), round(r), DARK, -1)
    if scene == 'marks':        # Quatro indentações, que ficam no lugar e só diminuem
        for cx, cy in ((180, 180), (520, 180), (180, 520), (520, 520)):
            for k in range(layers):
                volume[k][np.abs(x - cx) + np.abs(y - cy) < 50 - 2 * k] = DARK
    result = _align(camera(volume, 1, 6, seed))
    if result.failed:
        return np.nan
    # Quanto a última foto foi empurrada contra a inclinação, em relação ao que ela tinha
    return -result.movement(layers - 1)[0] / ((layers - 1) * shift)


def tilt():
    names = {'mixed': "Um poro inclinado entre poros sem direção", 'columnar': "Tudo inclinado para o mesmo lado",
             'marks': "Tudo inclinado, com 4 indentações"}
    rows = []
    for scene, name in names.items():
        lost = np.array(parallel(_tilted, [(scene, s) for s in range(5)]))
        lost = lost[~np.isnan(lost)]
        rows.append([name, len(lost), f"{100 * np.median(lost):.0f}%", f"{100 * lost.min():.0f}% a {100 * lost.max():.0f}%",
                     f"{np.degrees(np.arctan(1 - np.median(lost))):.0f}°"])
    table("Inclinação real de 45° que o alinhamento apaga (5 amostras de cada)",
          ['Material', 'Alinhadas', 'Inclinação apagada', 'Faixa', 'Inclinação que sobra'], rows)


PARTS = {f.__name__: f for f in (shapes, slices, interval, focus, treatments, marks, vickers, align, tilt)}

if __name__ == '__main__':
    for part in sys.argv[1:] or PARTS:
        PARTS[part]()
