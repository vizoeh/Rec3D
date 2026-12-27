"""
Medição de cada objeto do volume (poro, partícula, grão, fibra, célula...) e da confiança que os
números merecem. No código, "poro" é qualquer objeto: foi o primeiro a ser medido.

Cada foto representa uma fatia com a espessura real da sua camada. Os objetos são separados
por conectividade 3D e, se pedido, nos pescoços entre eles (ver splitting.py). Nunca passam por
reamostragem: o volume de um poro é a soma de área x espessura das fatias em que ele aparece.
"""
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import cv2
import numpy as np
from scipy import stats
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

from alignment import find_label
from splitting import split_objects

# Maior erro esperado (95% dos casos) no volume de um elipsoide atravessado por n fatias.
# Simulado com 4 milhões de esferas cortadas ao acaso; esticar a esfera não muda o resultado.
# Com 1 fatia o erro passa de 100% e não há estimativa. Ver docs/medicao-de-poros.md.
SAMPLING_ERROR = {2: 0.20, 3: 0.08, 4: 0.04, 5: 0.03}

BLOCKS = 4              # A área é dividida em BLOCKS x BLOCKS para estimar a variação
GRAY_STEP = 10          # Quanto o limiar varia no teste de sensibilidade
SIDE_COVERED = 0.8      # Mancha escura que cobre isto de um lado da foto está fora da amostra
BLACK_COVERED = 0.1     # O mesmo, para preto puro, que é o preenchimento do alinhamento
MARK_MIN_RADIUS = 8     # Menor raio inscrito, em px, para reconhecer uma indentação
MARK_LEVELS = (1, 0.6, 0.4)     # A borda desfocada arredonda a indentação; o miolo mais escuro, não
MARK_MARGIN = 0.1       # Folga em volta da indentação, em relação ao tamanho dela
MARK_TONE = 0.45        # Sem uma fase escura, indentação e fundo são o que é mais escuro que isto x a mediana


class PoresCancelled(Exception):
    pass


@dataclass
class Settings:
    threshold: int = 128            # Vale para toda foto que não esteja em `own`
    own: dict = field(default_factory=dict)         # Limiar próprio de algumas fotos: {índice: tom}
    bright: bool = False            # Mede o que está acima do limiar (partículas claras)
    band: tuple = None              # (menor, maior) tom, os dois incluídos: mede o que está entre eles, sem o limiar
    dark: bool = False              # Há outra fase, a do que é mais escuro que o limiar: ele acha as indentações
    split: float = 0                # Separa objetos onde o pescoço é mais estreito que isto x o menor deles
    min_voxels: int = 20            # Objetos menores que isto são tratados como ruído
    skip_marks: bool = True         # Indentações e etiqueta da barra de escala
    skip_outside: bool = True       # Resina ou fundo que cobre um lado da foto
    regions: list = field(default_factory=list)     # [(x0, y0, x1, y1), ...] em px da foto

    def threshold_of(self, layer):
        return self.own.get(int(layer), self.threshold)

    def pick(self, tones, threshold, change=0):
        """Quais tons são desta fase. change: com o limiar tantos tons acima, ou a faixa mais larga."""
        if self.band:
            return (tones >= self.band[0] - change) & (tones <= self.band[1] + change)
        dark = tones < threshold + change
        return ~dark if self.bright else dark

    def mark_tone(self, photo, threshold):
        """Tom abaixo do qual se procuram indentações e fundo."""
        if self.dark or not (self.bright or self.band):
            return threshold
        return MARK_TONE * float(np.median(photo))


class PoreAnalysis:
    """
    Resultado da medição. As colunas de `pores` têm uma posição por poro, do maior ao menor;
    o poro i tem o número i + 1 na tabela e no mapa exportado.
    """

    def __init__(self, shape, box, layers, thickness, pixel, settings):
        self.shape = shape              # (altura, largura) da área analisada, em px
        self.box = box
        self.layers = layers            # Índice das fotos analisadas
        self.thickness = thickness      # Espessura de cada uma, na unidade real
        self.pixel = pixel
        self.settings = settings
        self.index = []                 # Por camada: posição dos px dos poros...
        self.label = []                 # ...e o número do poro de cada um
        self.excluded = []              # Por camada: px fora da análise, ou None
        self.marks = []                 # Cantos (4, 2) das indentações achadas, em px da área
        self.pores = {}
        self.block_area = None          # Área analisada: (camada, bloco)
        self.histogram = None           # Tons de cinza analisados: (camada, 256)
        self.noise_volume = 0.0         # O que ficou abaixo do tamanho mínimo
        self.contacts = {}              # Ligações entre objetos separados: 'a', 'b' (números), 'width', 'area', 'ratio'
        self.networks = {}              # Grupos de objetos que se tocam, do maior ao menor: 'volume', 'count', 'spans'

    def __len__(self):
        return len(self.pores['volume'])

    def labels(self, i):
        """Mapa da camada i: 0 fora dos poros e o número do poro nos demais px."""
        image = np.zeros(self.shape[0] * self.shape[1], np.int32)
        image[self.index[i]] = self.label[i]
        return image.reshape(self.shape)

    def summary(self, ignored=()):
        """
        Números gerais, sem os poros da lista `ignored` (números da tabela).
        Um objeto ignorado sai também do volume analisado: ali não se sabe o que havia.
        """
        keep = np.ones(len(self) + 1, bool)
        keep[0] = False
        keep[list(ignored)] = False
        area = self.pixel[0] * self.pixel[1]

        n_blocks = BLOCKS * BLOCKS
        pore_blocks = np.zeros((len(self.layers), n_blocks))
        lost_blocks = np.zeros_like(pore_blocks)
        for i, (index, label) in enumerate(zip(self.index, self.label)):
            blocks = _block_of(index, self.shape)
            kept = keep[label]
            pore_blocks[i] = np.bincount(blocks[kept], minlength=n_blocks)
            lost_blocks[i] = np.bincount(blocks[~kept], minlength=n_blocks)
        analysed_blocks = self.block_area - lost_blocks

        thickness = self.thickness[:, None]
        pore = (pore_blocks * thickness).sum(axis=0) * area
        analysed = (analysed_blocks * thickness).sum(axis=0) * area
        total = analysed.sum()
        porosity = pore.sum() / total if total else 0.0
        layer_area = analysed_blocks.sum(axis=1)

        chosen = keep[1:]
        volume = self.pores['volume'][chosen]
        full = self.shape[0] * self.shape[1] * area * self.thickness.sum()
        return {
            'count': int(chosen.sum()),
            'porosity': float(porosity),
            'interval': _block_interval(pore, analysed),
            'pore_volume': float(pore.sum()),
            'analysed_volume': float(total),
            'excluded': float(1 - total / full),
            'noise': float(self.noise_volume / total) if total else 0.0,
            'density': float(chosen.sum() / total) if total else 0.0,
            'mean_volume': float(volume.mean()) if len(volume) else 0.0,
            'median_diameter': float(np.median(self.pores['diameter'][chosen])) if len(volume) else 0.0,
            'largest_diameter': float(self.pores['diameter'][chosen].max()) if len(volume) else 0.0,
            'layer_fraction': np.divide(pore_blocks.sum(axis=1), layer_area,
                                        out=np.zeros(len(self.layers)), where=layer_area > 0),
            'layer_area': layer_area * area,
            'layer_count': np.array([len(np.unique(label[keep[label]])) for label in self.label]),
        }

    def thresholds(self):
        """Limiar usado em cada camada analisada."""
        return np.array([self.settings.threshold_of(k) for k in self.layers])

    def dark_fraction(self, change=0):
        """
        Fração da área analisada que seria poro com o limiar de cada foto `change` tons
        acima (ou com a faixa de tons mais larga nos dois lados), sem separar objetos.
        """
        counts = (self.histogram * self.settings.pick(np.arange(256), self.thresholds()[:, None], change)).sum(axis=1)
        weighted = (self.histogram.sum(axis=1) * self.thickness).sum()
        return float((counts * self.thickness).sum() / weighted) if weighted else 0.0


def analyse(volume, thickness, pixel, settings, box=None, progress=None):
    """
    Args:
        volume: array (camadas, altura, largura) de 8 bits, em escala de cinza
        thickness: espessura real de cada camada
        pixel: (largura, altura) do pixel, na mesma unidade da espessura
        box: ((z0, z1), (y0, y1), (x0, x1)), z na unidade da espessura; None usa tudo
        progress: função(feito, total) que devolve False para cancelar

    Returns:
        PoreAnalysis
    """
    thickness = np.asarray(thickness, float)
    edges = np.concatenate([[0], np.cumsum(thickness)])
    if box is None:
        box = ((0, edges[-1]), (0, volume.shape[1]), (0, volume.shape[2]))
    (z0, z1), (y0, y1), (x0, x1) = box
    # Quanto de cada camada está no recorte. Com espessura 0 (duas fotos com a mesma altura), nada
    slab = np.diff(np.clip(edges, z0, z1))
    layers = np.flatnonzero(slab > 0)
    slab = slab[layers]
    result = PoreAnalysis((y1 - y0, x1 - x0), box, layers, slab, pixel, settings)

    steps = (5 if settings.split else 2) * len(layers)
    done = 0

    def tick():
        nonlocal done
        done += 1
        if progress and not progress(done, steps):
            raise PoresCancelled()

    def run(task, items):
        """Uma tarefa por camada, em paralelo, na ordem."""
        results = []
        with ThreadPoolExecutor(min(8, os.cpu_count() or 1)) as pool:
            pending = [pool.submit(task, *item) for item in items]
            for future in pending:
                results.append(future.result())
                try:
                    tick()
                except PoresCancelled:
                    for other in pending:
                        other.cancel()
                    raise
        return results

    regions = [volume[k, y0:y1, x0:x1] for k in layers]
    thresholds = result.thresholds()
    automatic = run(_automatic_exclusions, [(volume[k], (y0, y1, x0, x1), settings, threshold)
                                            for k, threshold in zip(layers, thresholds)])

    # Uma indentação destrói o que havia ali em todas as camadas que ela atravessa, e o
    # fundo dela muda de tamanho com o polimento: a coluna inteira sai da análise.
    column = np.zeros(result.shape, np.uint8)
    for rx0, ry0, rx1, ry1 in settings.regions:
        rows = slice(max(0, ry0 - y0), max(0, ry1 - y0))
        columns = slice(max(0, rx0 - x0), max(0, rx1 - x0))
        column[rows, columns] = 1
    result.marks = [cv2.boxPoints(mark) for mark in _confirmed([marks for _, marks in automatic])]
    for corners in result.marks:
        cv2.fillPoly(column, [np.rint(corners).astype(np.int32)], 1)
    column = column.astype(bool) if column.any() else None

    found = run(_layer_objects, [(region, own, column, settings, threshold)
                                 for region, (own, _), threshold in zip(regions, automatic, thresholds)])
    result.excluded = [f['excluded'] for f in found]
    result.block_area = np.array([f['block_area'] for f in found], float)
    result.histogram = np.array([f['histogram'] for f in found])
    _join_layers(result, found, tick)
    return result


def _automatic_exclusions(photo, window, settings, threshold):
    """(máscara só desta camada ou None, indentações) para uma foto."""
    y0, y1, x0, x1 = window
    threshold = settings.mark_tone(photo, threshold)
    region = photo[y0:y1, x0:x1]
    excluded = None
    dark = (region < threshold).astype(np.uint8)
    count, label, box, _ = cv2.connectedComponentsWithStats(dark, connectivity=8)

    outside = set()
    for side in (label[0], label[-1], label[:, 0], label[:, -1]):
        covered = np.bincount(side, minlength=count)
        covered[0] = 0
        outside.update(np.flatnonzero(covered >= SIDE_COVERED * len(side)).tolist())
    # O alinhamento deixa cunhas de preto puro nas bordas
    for side, gray in ((label[0], region[0]), (label[-1], region[-1]),
                       (label[:, 0], region[:, 0]), (label[:, -1], region[:, -1])):
        covered = np.bincount(side, gray == 0, minlength=count)
        covered[0] = 0
        outside.update(np.flatnonzero(covered >= BLACK_COVERED * len(side)).tolist())
    if settings.skip_outside and outside:
        excluded = np.isin(label, list(outside))

    marks = []
    if settings.skip_marks:
        marks = find_marks(region, threshold)
        scale_label = find_label(photo)
        if scale_label is not None:
            x, y, w, h = scale_label
            margin = max(3, h // 10)
            rows = slice(max(0, y - margin - y0), max(0, y + h + margin - y0))
            columns = slice(max(0, x - margin - x0), max(0, x + w + margin - x0))
            if excluded is None:
                excluded = np.zeros(region.shape, bool)
            excluded[rows, columns] = True
    return excluded, marks


def find_marks(region, threshold):
    """Retângulos (centro, lados, ângulo) das indentações de base quadrada de uma foto."""
    marks = []
    for level in MARK_LEVELS:
        dark = (region < threshold * level).astype(np.uint8)
        _, label, box, _ = cv2.connectedComponentsWithStats(dark, connectivity=8)
        size = 2 * MARK_MIN_RADIUS
        large = (box[:, cv2.CC_STAT_WIDTH] >= size) & (box[:, cv2.CC_STAT_HEIGHT] >= size)
        for i in np.flatnonzero(large[1:]) + 1:
            x, y, w, h, area = box[i]
            # Quem encosta na borda da foto não está inteiro; ali costuma ser o fundo
            if area < np.pi * MARK_MIN_RADIUS ** 2 or not (x and y and x + w < dark.shape[1] and y + h < dark.shape[0]):
                continue
            found = _square_core((label[y:y + h, x:x + w] == i).astype(np.uint8))
            if found is None:
                continue
            (cx, cy), sides, angle = found
            cx, cy = cx + x, cy + y
            if any(np.hypot(cx - m[0][0], cy - m[0][1]) < min(m[1]) / 2 for m in marks):
                continue
            # O retângulo cresce até a borda da mancha no limiar da medição
            reach = int(max(sides)) + 1
            rows = slice(max(0, int(cy) - reach), int(cy) + reach)
            columns = slice(max(0, int(cx) - reach), int(cx) + reach)
            around = (region[rows, columns] < threshold).astype(np.uint8)
            radius = cv2.distanceTransform(around, cv2.DIST_L2, 5)[int(cy) - rows.start, int(cx) - columns.start]
            grow = max(1.0, 2 * radius / min(sides)) * (1 + 2 * MARK_MARGIN)
            marks.append(((cx, cy), (sides[0] * grow, sides[1] * grow), angle))
    return marks


def _square_core(blob):
    """
    Retângulo do miolo da mancha se ele for quadrado, ou None.

    Trincas e poros encostados são removidos antes por uma abertura. O que sobra precisa
    preencher o retângulo: um círculo preenche 79%; uma indentação, 86% ou mais.
    """
    padded = cv2.copyMakeBorder(blob, 1, 1, 1, 1, cv2.BORDER_CONSTANT)
    distance = cv2.distanceTransform(padded, cv2.DIST_L2, 5)
    _, radius, _, centre = cv2.minMaxLoc(distance)
    if radius < MARK_MIN_RADIUS:
        return None
    size = 2 * int(0.35 * radius) + 1
    opened = cv2.morphologyEx(padded, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size)))
    _, label = cv2.connectedComponents(opened, connectivity=4)
    points = cv2.findNonZero((label == label[centre[1], centre[0]]).astype(np.uint8))
    (cx, cy), (w, h), angle = cv2.minAreaRect(points)
    w, h = w + 1, h + 1     # minAreaRect mede entre centros de px
    if min(w, h) < 0.85 * max(w, h) or len(points) < 0.86 * w * h:
        return None
    return (cx - 1, cy - 1), (w, h), angle


def _confirmed(marks_by_layer):
    """
    Indentações vistas em pelo menos duas fotos. Com menos de três fotos, todas: não há
    como conferir. Um poro pode parecer quadrado em uma foto; em duas, no mesmo lugar, é raro.
    """
    everything = [(i, mark) for i, marks in enumerate(marks_by_layer) for mark in marks]
    if len(marks_by_layer) < 3:
        return [mark for _, mark in everything]
    return [mark for i, mark in everything
            if any(i != j and np.hypot(mark[0][0] - other[0][0], mark[0][1] - other[0][1]) < min(mark[1]) / 4
                   for j, other in everything)]


def _layer_objects(region, own, column, settings, threshold):
    """Objetos 2D de uma camada, com o que é preciso para somá-los em 3D."""
    excluded = own if column is None else column if own is None else own | column
    mask = settings.pick(region, threshold)
    if excluded is None:
        valid = None
    else:
        mask = mask & ~excluded
        valid = (~excluded).astype(np.uint8)
    h, w = region.shape
    count, label, box, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=8)

    flat = label.ravel()
    index = np.flatnonzero(flat).astype(np.int32)
    label = flat[index] - 1
    near = None if excluded is None else cv2.dilate(
        excluded.astype(np.uint8), np.ones((3, 3), np.uint8)).ravel()[index]
    left, top = box[1:, cv2.CC_STAT_LEFT], box[1:, cv2.CC_STAT_TOP]
    sides = left, top, left + box[1:, cv2.CC_STAT_WIDTH], top + box[1:, cv2.CC_STAT_HEIGHT]

    if valid is None:
        rows = np.diff(_block_edges(h))
        block_area = np.outer(rows, np.diff(_block_edges(w))).ravel()
    else:
        rows = np.add.reduceat(valid, _block_edges(h)[:-1], axis=0, dtype=np.int64)
        block_area = np.add.reduceat(rows, _block_edges(w)[:-1], axis=1).ravel()
    return {
        'index': index, 'near': near, 'excluded': excluded, 'block_area': block_area,
        'histogram': cv2.calcHist([region], [0], valid, [256], [0, 256]).ravel(),
        **_piece_sums(index, label, count - 1, near, (h, w), sides),
    }


def _piece_sums(index, label, n, near, shape, sides=None):
    """O que é preciso saber de cada um dos n objetos de uma camada. sides: (esquerda, topo, direita, base)."""
    h, w = shape
    y, x = np.divmod(index, w)
    if sides is None:
        sides = np.full(n, w), np.full(n, h), np.zeros(n, int), np.zeros(n, int)
        for function, values, out in ((np.minimum, x, sides[0]), (np.minimum, y, sides[1]),
                                      (np.maximum, x + 1, sides[2]), (np.maximum, y + 1, sides[3])):
            function.at(out, label, values)
    left, top, right, bottom = sides
    x, y = x + 0.5, y + 0.5

    def total(weights=None):
        return np.bincount(label, weights, minlength=n).astype(float)

    # Poro encostado na borda ou no que foi excluído continua do outro lado
    side = (left == 0) | (top == 0) | (right == w) | (bottom == h)
    if near is not None:
        side = side | (np.bincount(label, near, minlength=n) > 0)
    return {
        'label': label, 'n': n, 'area': total(), 'x': total(x), 'y': total(y), 'xx': total(x * x),
        'yy': total(y * y), 'xy': total(x * y), 'side': side, 'left': left, 'top': top, 'right': right,
        'bottom': bottom,
    }


def _links(upper, lower, shape):
    """Pares (objeto de cima, objeto de baixo) que se tocam por face, aresta ou quina."""
    h, w = shape
    if not upper['n'] or not lower['n']:
        return np.empty((2, 0), int)
    grid = np.zeros((h + 2, w + 2), np.int32)       # A moldura evita que uma linha emende na outra
    y, x = np.divmod(lower['index'], w)
    grid[y + 1, x + 1] = lower['label'] + 1
    grid = grid.ravel()
    y, x = np.divmod(upper['index'], w)
    position = (y + 1) * (w + 2) + x + 1
    pairs = []
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            other = grid[position + dy * (w + 2) + dx]
            hit = other > 0
            pairs.append(np.unique(upper['label'][hit].astype(np.int64) * lower['n'] + other[hit] - 1))
    return np.stack(np.divmod(np.unique(np.concatenate(pairs)), lower['n']))


def _split(result, found, group, tick):
    """
    Troca os objetos 2D de cada camada pelos pedaços dos objetos 3D separados nos pescoços.

    Returns:
        (camadas, objeto 3D de cada pedaço, grupo de cada pedaço antes de separar, número de objetos, ligações)
    """
    settings = result.settings
    labels, count, contacts = split_objects([f['index'] for f in found], result.shape, result.thickness, result.pixel,
                                            settings.split, settings.min_voxels, tick)
    layers, parts, groups, start = [], [], [], 0
    for f, label in zip(found, labels):
        part, piece = np.unique(label, return_inverse=True)
        together = np.zeros(len(part), int)
        together[piece] = group[start:start + f['n']][f['label']]
        start += f['n']
        layers.append({**f, **_piece_sums(f['index'], piece, len(part), f['near'], result.shape)})
        parts.append(part)
        groups.append(together)
    return layers, np.concatenate(parts).astype(int), np.concatenate(groups), count, contacts


def _join_layers(result, found, tick):
    """Une os objetos 2D em poros 3D e calcula as medidas de cada um."""
    starts = np.concatenate([[0], np.cumsum([f['n'] for f in found])]).astype(int)
    pairs = [np.empty((2, 0), int)]
    for i in range(len(found) - 1):
        pairs.append(_links(found[i], found[i + 1], result.shape) + starts[i:i + 2, None])
    a, b = np.concatenate(pairs, axis=1)
    n_objects = starts[-1]
    count, group = connected_components(
        coo_matrix((np.ones(len(a), bool), (a, b)), (n_objects, n_objects)), directed=False)
    together, contacts = group, None
    if result.settings.split and n_objects:
        found, group, together, count, contacts = _split(result, found, group, tick)
        starts = np.concatenate([[0], np.cumsum([f['n'] for f in found])]).astype(int)

    layer = np.repeat(np.arange(len(found)), np.diff(starts))
    part = {key: np.concatenate([f[key] for f in found]) for key in
            ('area', 'x', 'y', 'xx', 'yy', 'xy', 'side', 'left', 'top', 'right', 'bottom')}
    dx, dy = result.pixel
    t = result.thickness[layer]
    bottom_edge = np.cumsum(result.thickness)
    middle = (bottom_edge - result.thickness / 2)[layer]

    def total(values):
        return np.bincount(group, values, minlength=count)

    def extreme(function, values, start):
        out = np.full(count, start, float)
        function.at(out, group, values)
        return out

    voxels = total(part['area'])
    weight = part['area'] * t
    size = total(weight)                            # Volume em px² x espessura
    volume = size * dx * dy
    noise = voxels < result.settings.min_voxels
    result.noise_volume = float(volume[noise].sum())
    order = np.flatnonzero(~noise)
    order = order[np.argsort(-volume[order], kind='stable')]

    # Momentos: o elipsoide de mesmo volume e inércia dá os três eixos do poro.
    # As parcelas /12 são a extensão do próprio voxel.
    with np.errstate(invalid='ignore', divide='ignore'):
        cx, cy, cz = (total(part['x'] * t) / size * dx, total(part['y'] * t) / size * dy,
                      total(weight * middle) / size)
        tensor = np.empty((count, 3, 3))
        tensor[:, 0, 0] = (total(part['xx'] * t) / size + 1 / 12) * dx * dx - cx * cx
        tensor[:, 1, 1] = (total(part['yy'] * t) / size + 1 / 12) * dy * dy - cy * cy
        tensor[:, 2, 2] = total(weight * (middle ** 2 + t ** 2 / 12)) / size - cz * cz
        tensor[:, 0, 1] = tensor[:, 1, 0] = total(part['xy'] * t) / size * dx * dy - cx * cy
        tensor[:, 0, 2] = tensor[:, 2, 0] = total(part['x'] * t * middle) / size * dx - cx * cz
        tensor[:, 1, 2] = tensor[:, 2, 1] = total(part['y'] * t * middle) / size * dy - cy * cz
    values, vectors = np.linalg.eigh(tensor[order])
    axes = 2 * np.sqrt(5 * np.maximum(values[:, ::-1], 0))
    tilt = np.degrees(np.arcsin(np.clip(np.abs(vectors[:, 2, 2]), 0, 1)))
    # Na foto, Y cresce para baixo: o sinal deixa o ângulo no sentido anti-horário, como se lê
    azimuth = np.degrees(np.arctan2(-vectors[:, 1, 2], vectors[:, 0, 2])) % 180

    first, last = extreme(np.minimum, layer, np.inf), extreme(np.maximum, layer, -1)
    height = extreme(np.maximum, bottom_edge[layer], 0) - extreme(np.minimum, bottom_edge[layer] - t, np.inf)
    # Com espessuras irregulares, o que limita é a fatia mais grossa
    slices = np.floor(height / extreme(np.maximum, t, 0) + 1e-6).astype(int)
    result.pores = {
        'volume': volume[order], 'diameter': np.cbrt(6 * volume[order] / np.pi), 'voxels': voxels[order].astype(int),
        'max_area': extreme(np.maximum, part['area'], 0)[order] * dx * dy,
        'x': cx[order], 'y': cy[order], 'z': cz[order],
        'size_x': (extreme(np.maximum, part['right'], 0) - extreme(np.minimum, part['left'], np.inf))[order] * dx,
        'size_y': (extreme(np.maximum, part['bottom'], 0) - extreme(np.minimum, part['top'], np.inf))[order] * dy,
        'size_z': height[order],
        'major': axes[:, 0], 'middle': axes[:, 1], 'minor': axes[:, 2], 'tilt': tilt, 'azimuth': azimuth,
        'elongation': axes[:, 0] / np.maximum(axes[:, 1], 1e-300),
        'first': first[order].astype(int), 'layers': (last - first + 1)[order].astype(int),
        'slices': slices[order],
        'cut': ((extreme(np.maximum, part['side'], 0) > 0) | (first == 0) | (last == len(found) - 1))[order],
    }

    number = np.zeros(count, np.int32)
    number[order] = np.arange(1, len(order) + 1)
    for i, f in enumerate(found):
        label = number[group[starts[i]:starts[i + 1]]][f['label']]
        kept = label > 0
        result.index.append(f['index'][kept])
        result.label.append(label[kept])
    _connect(result, part, layer, group, together, number, contacts)


def _connect(result, part, layer, group, together, number, contacts):
    """Ligações entre os objetos separados, e as redes: grupos de objetos que se tocam."""
    n = len(result)
    neighbours = np.zeros(n, int)
    if contacts is not None:
        a, b = number[contacts['a']], number[contacts['b']]
        kept = (a > 0) & (b > 0)        # Fora o que é ruído
        a, b = a[kept], b[kept]
        order = np.lexsort((np.maximum(a, b), np.minimum(a, b)))
        result.contacts = {
            'a': np.minimum(a, b)[order], 'b': np.maximum(a, b)[order], 'area': contacts['area'][kept][order],
            'width': contacts['width'][kept][order] * np.sqrt(np.prod(result.pixel)),
            'ratio': contacts['ratio'][kept][order]}
        neighbours = np.bincount(np.concatenate([a, b]) - 1, minlength=n)

    count = int(together.max()) + 1 if len(together) else 0
    own = np.zeros(len(number), int)
    own[group] = together               # A rede de cada objeto
    network = np.zeros(n, int)
    network[number[number > 0] - 1] = own[number > 0]
    volume = np.bincount(network, result.pores['volume'], count)

    # Uma rede atravessa a área analisada quando toca os dois lados dela
    h, w = result.shape
    spans = []
    for low, high in ((part['left'] == 0, part['right'] == w), (part['top'] == 0, part['bottom'] == h),
                      (layer == 0, layer == len(result.layers) - 1)):
        spans.append((np.bincount(together, low, count) > 0) & (np.bincount(together, high, count) > 0))
    order = np.argsort(-volume, kind='stable')[:np.count_nonzero(volume)]
    place = np.zeros(count, int)
    place[order] = np.arange(1, len(order) + 1)
    result.networks = {'volume': volume[order], 'count': np.bincount(network, minlength=count)[order],
                       'spans': np.array(spans).T[order] if count else np.zeros((0, 3), bool)}
    result.pores['neighbours'], result.pores['network'] = neighbours, place[network]


def connection(analysis, ignored=()):
    """
    Quanto os objetos estão ligados entre si, sem os ignorados.

    Returns:
        dict com 'networks' (grupos que se tocam), 'largest' (parte do volume no maior deles), 'spans'
        (se algum atravessa em X, Y e Z), 'contacts', 'neighbours' (média por objeto), e a mediana da
        largura ('width') e da área ('area') das ligações
    """
    keep = np.ones(len(analysis), bool)
    keep[np.asarray(list(ignored), int) - 1] = False
    network = analysis.pores['network'][keep]
    volume = np.bincount(network, analysis.pores['volume'][keep]) if len(network) else np.zeros(1)
    present = np.unique(network) - 1
    c = analysis.contacts
    used = keep[c['a'] - 1] & keep[c['b'] - 1] if c else np.zeros(0, bool)
    number = int(np.count_nonzero(used))
    return {
        'networks': len(present), 'largest': float(volume.max() / volume.sum()) if len(network) else 0.0,
        'spans': tuple(bool(v) for v in analysis.networks['spans'][present].any(axis=0)) if len(present) else (False,) * 3,
        'contacts': number, 'neighbours': 2 * number / max(1, np.count_nonzero(keep)),
        'width': float(np.median(c['width'][used])) if number else 0.0,
        'area': float(np.median(c['area'][used])) if number else 0.0,
    }


def _block_edges(size):
    return np.arange(BLOCKS + 1) * size // BLOCKS


def _block_of(index, shape):
    y, x = np.divmod(index, shape[1])
    rows = np.repeat(np.arange(BLOCKS), np.diff(_block_edges(shape[0])))
    columns = np.repeat(np.arange(BLOCKS), np.diff(_block_edges(shape[1])))
    return rows[y] * BLOCKS + columns[x]


def _block_interval(pore, analysed):
    """
    Intervalo de 95% da porosidade pela diferença entre blocos da área analisada.

    Cada bloco soma todas as camadas: camadas vizinhas cortam os mesmos poros, e contá-las
    como amostras independentes daria uma certeza que não existe.
    """
    used = analysed > 0
    m, total = np.count_nonzero(used), analysed.sum()
    if m < 4:
        return None
    ratio = pore.sum() / total
    residual = pore[used] - ratio * analysed[used]
    error = np.sqrt(m / (m - 1) * np.sum(residual ** 2)) / total * stats.t.ppf(0.975, m - 1)
    return float(max(0, ratio - error)), float(min(1, ratio + error))


def size_classes(diameters):
    """(quantos em cada faixa, limites das faixas) para um gráfico. As faixas crescem em progressão geométrica."""
    if not len(diameters):
        return np.zeros(0), np.zeros(1)
    low, high = float(diameters.min()), float(diameters.max())
    bins = int(np.clip(np.ceil(np.log2(len(diameters))) + 1, 1, 14)) if high > low * 1.001 else 1
    if bins == 1:
        return np.array([len(diameters)]), np.array([low, high])
    edges = np.geomspace(low, high, bins + 1)
    edges[[0, -1]] = low, high      # O arredondamento não pode deixar o menor ou o maior de fora
    return np.histogram(diameters, edges)[0], edges


def pore_error(slices):
    """Erro esperado no volume de um poro inteiro, de 0 a 1, ou None com uma fatia só."""
    return None if slices < 2 else SAMPLING_ERROR[min(int(slices), 5)]


# Confiança nos números

GOOD, CAUTION, POOR = 'good', 'caution', 'poor'
WHOLE_SLICES, SHAPE_SLICES = 3, 5       # Fatias para confiar no volume e na forma de um poro


def typical_width(analysis, ignored=()):
    """Mediana da largura dos poros nas fotos: o diâmetro do círculo com a maior área de cada um."""
    keep = np.ones(len(analysis), bool)
    keep[np.asarray(list(ignored), int) - 1] = False
    area = analysis.pores['max_area'][keep]
    return float(np.median(2 * np.sqrt(area / np.pi))) if len(area) else 0.0


def reliability(analysis, summary, ignored=()):
    """
    Quanto confiar em cada resultado.

    Returns:
        dict com 'porosity', 'volume' e 'shape' em GOOD, CAUTION ou POOR, e os números que
        levaram a isso. Os textos ficam na interface.
    """
    keep = np.ones(len(analysis), bool)
    keep[np.asarray(list(ignored), int) - 1] = False
    cut, slices = analysis.pores['cut'][keep], analysis.pores['slices'][keep]
    count = max(1, len(cut))
    whole = int(np.count_nonzero(~cut & (slices >= WHOLE_SLICES)))
    shaped = int(np.count_nonzero(~cut & (slices >= SHAPE_SLICES)))
    height = float(analysis.thickness.sum())
    width = typical_width(analysis, ignored)
    now = analysis.dark_fraction()
    lower = analysis.dark_fraction(-GRAY_STEP)
    higher = analysis.dark_fraction(GRAY_STEP)

    interval, porosity = summary['interval'], summary['porosity']
    spread = (interval[1] - interval[0]) / 2 / porosity if interval and porosity else None
    change = max(abs(lower - now), abs(higher - now)) / now if now else 0.0
    if spread is None or spread > 0.5 or change > 0.5:
        porosity_level = POOR
    elif spread > 0.2 or change > 0.2 or height < width:
        porosity_level = CAUTION
    else:
        porosity_level = GOOD

    def level(good):
        return GOOD if good >= 0.8 * count else CAUTION if good >= 0.5 * count else POOR

    return {
        'porosity': porosity_level, 'volume': level(whole), 'shape': level(shaped),
        'count': len(cut), 'whole': whole, 'shaped': shaped,
        'cut': int(np.count_nonzero(cut)), 'single': int(np.count_nonzero(~cut & (slices < 2))),
        'height': height, 'width': width, 'step': width / SHAPE_SLICES,
        'spread': spread, 'threshold_range': tuple(sorted((lower, higher))), 'threshold_change': change,
        'thickest': float(analysis.thickness.max()),
    }
