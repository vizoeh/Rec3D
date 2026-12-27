"""
Separa objetos encostados e mede a ligação entre eles.

Em cada foto, a distância de um px até a borda do objeto diz a largura dele ali. Subindo sempre
para o vizinho de maior largura, na mesma foto ou nas vizinhas, cada px chega ao miolo de uma parte.
Entre dois miolos há um pescoço, o ponto mais estreito do caminho mais largo que os liga: as partes
são objetos diferentes se ele é bem mais estreito que a menor delas.

A largura é medida nas fotos, e não em 3D, porque a distância entre as fotos costuma ser parecida com
o tamanho do objeto, e o que há acima da primeira e abaixo da última não é conhecido.
"""
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np

MIN_WIDTH = 5       # Uma parte mais estreita que isto, em px, é irregularidade da borda
MAX_HOLE = 4        # Um furo até este tamanho, em px, é ruído; um maior pode ser o vão entre objetos encostados
FORWARD = ((0, 0, 1), (0, 1, -1), (0, 1, 0), (0, 1, 1), *((1, dy, dx) for dy in (-1, 0, 1) for dx in (-1, 0, 1)))
FACES = ((0, 0, 1), (0, 1, 0), (1, 0, 0))


class _Grid:
    """Os px dos objetos, numerados em sequência por todas as camadas, e quem é vizinho de quem."""

    def __init__(self, indexes, shape):
        self.indexes, (self.height, self.width) = indexes, shape
        self.starts = np.concatenate([[0], np.cumsum([len(i) for i in indexes])]).astype(np.int64)
        # Metade da memória, enquanto o número couber
        self.dtype = np.int32 if self.starts[-1] < 2 ** 31 - 1 else np.int64

    def cells(self, layer):
        y, x = np.divmod(self.indexes[layer], self.width)
        return (y + 1) * (self.width + 2) + x + 1       # A moldura evita que uma linha emende na outra

    def numbers(self, layer):
        """Mapa da camada: 0 fora dos objetos e o número do px, a partir de 1, dentro."""
        grid = np.zeros((self.height + 2) * (self.width + 2), self.dtype)
        if 0 <= layer < len(self.indexes):
            grid[self.cells(layer)] = np.arange(self.starts[layer], self.starts[layer + 1], dtype=self.dtype) + 1
        return grid

    def neighbours(self, layer, steps):
        """Para cada passo (camada, linha, coluna), o vizinho de cada px da camada; 0 onde não há."""
        cells, grids = self.cells(layer), {}
        for step in steps:
            dz, dy, dx = step
            if dz not in grids:
                grids[dz] = self.numbers(layer + dz)
            yield step, grids[dz][cells + dy * (self.width + 2) + dx]


def _strongest(pairs, values):
    """O maior valor de cada par, com os pares em ordem."""
    order = np.argsort(pairs, kind='stable')
    pairs, values = pairs[order], values[order]
    first = np.flatnonzero(np.diff(pairs, prepend=-1))
    return pairs[first], np.maximum.reduceat(values, first) if len(first) else values


def split_objects(indexes, shape, thickness, pixel, ratio, min_voxels, tick=lambda: None):
    """
    Args:
        indexes: por camada, a posição dos px dos objetos, em ordem crescente
        shape: (altura, largura) de cada camada
        ratio: as partes se separam onde o pescoço é mais estreito que isto, em relação à menor delas
        min_voxels: partes menores que isto ficam com a vizinha
        tick: chamada a cada camada pronta, 3 vezes por camada

    Returns:
        (parte de cada px, por camada; número de partes; ligações), com as ligações em um dict de
        arrays: 'a' e 'b' (as partes), 'width' (largura do pescoço em px), 'ratio' (em relação à menor
        das duas) e 'area' (da seção que as separa, na unidade real)
    """
    grid, count = _Grid(indexes, shape), len(indexes)

    def each(task):
        with ThreadPoolExecutor(4) as pool:
            results = []
            for result in pool.map(task, range(count)):
                results.append(result)
                tick()
        return results

    # 1. Largura do objeto em cada px, e o vizinho por onde ela mais cresce
    def widths(layer):
        mask = np.zeros(shape[0] * shape[1], np.uint8)
        mask[indexes[layer]] = 1
        # Um px de ruído no miolo faria a parte parecer estreita ali
        _, hole, box, _ = cv2.connectedComponentsWithStats(1 - mask.reshape(shape), connectivity=4)
        small = box[:, cv2.CC_STAT_AREA] <= MAX_HOLE
        small[0] = False
        mask = mask.reshape(shape) | small[hole].astype(np.uint8)
        if mask.all():
            return np.full(len(indexes[layer]), float(max(shape)), np.float32)
        return 2 * cv2.distanceTransform(mask, cv2.DIST_L2, cv2.DIST_MASK_PRECISE).ravel()[indexes[layer]] - 1

    with ThreadPoolExecutor(4) as pool:
        width = np.concatenate([[-1], *pool.map(widths, range(count))]).astype(np.float32)

    def climb(layer):
        best = np.arange(grid.starts[layer], grid.starts[layer + 1], dtype=grid.dtype) + 1
        steps = [(dz, dy, dx) for dz in (-1, 0, 1) for dy in (-1, 0, 1) for dx in (-1, 0, 1) if dz or dy or dx]
        top = width[best]
        for _, other in grid.neighbours(layer, steps):
            value = width[other]
            better = (value > top) | ((value == top) & (other > best))      # O número desempata
            best[better], top[better] = other[better], value[better]
        return best - 1

    parent = np.concatenate(each(climb)) if count else np.zeros(0, grid.dtype)
    width = width[1:]
    peaks = np.flatnonzero(parent == np.arange(len(parent)))
    while True:
        above = parent[parent]
        if np.array_equal(above, parent):
            break
        parent = above
    number = np.zeros(len(parent), grid.dtype)
    number[peaks] = np.arange(len(peaks))
    basin = number[parent]
    del parent, number
    n = len(peaks)

    # 2. O pescoço entre cada par de partes vizinhas
    def necks(layer):
        here = np.arange(grid.starts[layer], grid.starts[layer + 1])
        pairs, values = [], []
        for _, other in grid.neighbours(layer, FORWARD):
            hit = other > 0
            a, b = here[hit], other[hit] - 1
            hit = basin[a] != basin[b]
            a, b = a[hit], b[hit]
            pairs.append(np.minimum(basin[a], basin[b]).astype(np.int64) * n + np.maximum(basin[a], basin[b]))
            values.append(np.minimum(width[a], width[b]))
        return _strongest(np.concatenate(pairs), np.concatenate(values))

    found = each(necks)
    pairs, saddle = _strongest(np.concatenate([p for p, _ in found]), np.concatenate([v for _, v in found]))
    order = np.argsort(-saddle, kind='stable')
    first, second = np.divmod(pairs[order], n)
    links = list(zip(first.tolist(), second.tolist(), saddle[order].tolist()))

    # 3. Junta as partes sem pescoço entre elas, do mais largo ao mais estreito
    group, top = list(range(n)), width[peaks].tolist()
    size = np.bincount(basin, minlength=n).tolist()

    def root(i):
        while group[i] != i:
            group[i] = group[group[i]]
            i = group[i]
        return i

    def join(a, b):
        if top[a] < top[b]:
            a, b = b, a
        group[b] = a
        size[a] += size[b]

    for a, b, neck in links:
        a, b = root(a), root(b)
        if a != b:
            smaller = min(top[a], top[b])
            if smaller < MIN_WIDTH or neck >= ratio * smaller:
                join(a, b)
    for a, b, neck in links:
        a, b = root(a), root(b)
        if a != b and min(size[a], size[b]) < min_voxels:
            join(a, b)

    roots, part = np.unique([root(i) for i in range(n)], return_inverse=True) if n else (np.zeros(0, int),) * 2
    label = part.astype(grid.dtype)[basin] if n else basin
    del basin

    # 4. Tamanho das ligações que sobraram. A soma com sinal das faces dá a área da seção, sem os degraus
    dx, dy = pixel

    def sections(layer):
        here = np.arange(grid.starts[layer], grid.starts[layer + 1])
        pairs, faces = [], []
        for step, other in grid.neighbours(layer, FACES):
            hit = other > 0
            a, b = label[here[hit]], label[other[hit] - 1]
            hit = a != b
            a, b = a[hit], b[hit]
            pairs.append(np.minimum(a, b).astype(np.int64) * len(roots) + np.maximum(a, b))
            face = np.zeros((len(a), 3))
            face[:, FACES.index(step)] = np.where(a < b, 1, -1) * (
                dx * dy if step[0] else thickness[layer] * (dx if step[1] else dy))
            faces.append(face)
        pairs, where = np.unique(np.concatenate(pairs), return_inverse=True)
        faces = np.concatenate(faces)
        return pairs, np.stack([np.bincount(where, faces[:, k], len(pairs)) for k in range(3)], axis=1)

    found = each(sections)
    faces_of, where = np.unique(np.concatenate([p for p, _ in found]), return_inverse=True)
    vectors = np.concatenate([v for _, v in found])
    area = np.sqrt(sum(np.bincount(where, vectors[:, k], len(faces_of)) ** 2 for k in range(3)))

    a, b = (part[np.array(side, int)] for side in (first, second)) if n else (np.zeros(0, int),) * 2
    hit = a != b
    pairs, neck = _strongest(np.minimum(a, b)[hit] * len(roots) + np.maximum(a, b)[hit], saddle[order][hit])
    a, b = np.divmod(pairs, max(1, len(roots)))
    peak = np.array(top)[roots] if n else np.zeros(0)
    areas = np.zeros(len(pairs))
    areas[np.searchsorted(pairs, faces_of)] = area      # Quem só se toca pela quina fica com 0
    return np.split(label, grid.starts[1:-1]), len(roots), {
        'a': a, 'b': b, 'width': neck.astype(float), 'ratio': neck / np.minimum(peak[a], peak[b]), 'area': areas}
