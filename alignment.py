"""
Alinhamento automático do stack: translação, rotação e pequenas diferenças de ampliação.

1. Cada foto é comparada com as vizinhas em baixa resolução, em todos os deslocamentos
   e ângulos possíveis. Vale qualquer detalhe da imagem: não são necessárias marcas.
2. O encaixe é refinado em blocos espalhados pela foto, com precisão menor que 1 px.
3. As posições de todas as fotos são ajustadas juntas, para o erro não se acumular
   ao longo do stack.
"""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

import photos
from i18n import tr
from photos import list_photos as list_images

COARSE_SIZE = 384   # Maior lado, em px, da cópia usada na busca inicial
FINE_SIZE = 1024    # Maior lado, em px, da cópia usada no ajuste fino
BLOCK = 96          # Lado dos blocos comparados no ajuste fino
MIN_BLOCKS = 6      # Blocos que precisam concordar para aceitar um par de fotos
MAX_ANGLE = 14      # Maior rotação procurada entre duas fotos, em graus
MIN_OVERLAP = 0.35  # Parte da foto que precisa aparecer nas duas
MIN_CLARITY = 0.05  # Diferença mínima de correlação para o segundo melhor encaixe
NEIGHBOURS = 3      # Cada foto é comparada com as 3 anteriores


class AlignmentCancelled(Exception):
    pass


@dataclass
class Alignment:
    """Resultado do cálculo. As matrizes 2x3 levam cada foto para a referência."""
    files: list
    size: tuple                 # (largura, altura) das fotos
    reference: int
    matrices: list              # None quando a foto não pôde ser alinhada
    blocks: list                # Blocos em comum com as vizinhas, por foto
    errors: list                # Erro mediano desses blocos, em px

    @property
    def failed(self):
        return [f.name for f, m in zip(self.files, self.matrices) if m is None]

    def movement(self, i):
        """(dx, dy, graus, ampliação) aplicados à foto i, medidos no centro dela."""
        matrix, (w, h) = self.matrices[i], self.size
        centre = np.array([w / 2, h / 2])
        dx, dy = matrix[:, :2] @ centre + matrix[:, 2] - centre
        return dx, dy, np.degrees(np.arctan2(matrix[1, 0], matrix[0, 0])), np.hypot(matrix[0, 0], matrix[1, 0])


def read_gray8(path):
    """Lê a foto em 8 bits e 1 canal, com o contraste esticado se ela tiver 16 bits."""
    img = photos.read(path)
    if img.ndim == 3:
        img = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    if img.dtype != np.uint8:
        img = cv2.normalize(img, None, 0, 255, cv2.NORM_MINMAX, cv2.CV_8U)
    return img


def find_label(gray):
    """
    Procura a etiqueta branca da barra de escala gravada na foto.
    Retorna (x, y, largura, altura) ou None.
    """
    height, width = gray.shape
    white = (gray >= 250).astype(np.uint8)
    # Une o branco interrompido pelo texto e pela barra
    kernel = np.ones((max(3, height // 100),) * 2, np.uint8)
    closed = cv2.morphologyEx(white, cv2.MORPH_CLOSE, kernel)
    closed = cv2.morphologyEx(closed, cv2.MORPH_OPEN, kernel)
    _, _, stats, _ = cv2.connectedComponentsWithStats(closed)
    best = None
    for x, y, w, h, area in stats[1:]:
        near_edge = min(x, width - x - w) < 0.1 * width and min(y, height - y - h) < 0.1 * height
        if not (near_edge and 0.03 * width < w < 0.35 * width and 0.015 * height < h < 0.15 * height):
            continue
        if area < 0.9 * w * h or w < 1.2 * h:
            continue
        # A etiqueta é branco puro com texto preto; grãos claros não são
        inside = gray[y:y + h, x:x + w]
        if (inside >= 250).mean() > 0.5 and (inside < 60).mean() > 0.02:
            if best is None or area > best[4]:
                best = (x, y, w, h, area)
    return tuple(int(v) for v in best[:4]) if best else None


def _find_background(gray):
    """
    Máscara da área escura e grande encostada na borda (resina, fundo). O contorno
    dela é quase reto: deslizar uma foto ao longo dele parece um bom encaixe.
    """
    small = cv2.resize(gray, None, fx=0.125, fy=0.125, interpolation=cv2.INTER_AREA)
    dark = (cv2.GaussianBlur(small, (0, 0), 2) < 0.45 * np.median(small)).astype(np.uint8)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(dark)
    background = np.zeros_like(dark)
    height, width = dark.shape
    for k in range(1, count):
        x, y, w, h, area = stats[k]
        spans = w > 0.5 * width or h > 0.5 * height
        touches = x == 0 or y == 0 or x + w == width or y + h == height
        if area > 0.01 * dark.size and spans and touches:
            background[labels == k] = 1
    background = cv2.dilate(background, np.ones((7, 7), np.uint8))
    return cv2.resize(background, gray.shape[::-1], interpolation=cv2.INTER_NEAREST) > 0


def _normalize(gray, mask, size, sigma):
    """
    Reduz a foto e deixa só o detalhe local, em unidades de contraste. Assim, brilho,
    sombra e intensidade do ataque químico não interferem na comparação.
    """
    factor = size / max(gray.shape)
    img = cv2.resize(gray, None, fx=factor, fy=factor,
                     interpolation=cv2.INTER_AREA if factor < 1 else cv2.INTER_LINEAR).astype(np.float32)
    mask = cv2.resize(mask, img.shape[::-1], interpolation=cv2.INTER_AREA)

    def blur(values, s):
        return cv2.GaussianBlur(values, (0, 0), s)

    background = blur(img * mask, sigma) / (blur(mask, sigma) + 1e-3)
    detail = (blur(img, 1) - background) * mask
    visible = detail[mask > 0.5]
    noise = 1.48 * np.median(np.abs(visible)) if visible.size else 0
    return np.clip(detail / (noise + 2), -6, 6) * mask, mask


def _prepare(path):
    gray = read_gray8(path)
    mask = np.where(_find_background(gray), 0, 1).astype(np.float32)
    # A etiqueta fica parada enquanto a amostra se move: não pode servir de referência
    label = find_label(gray)
    if label:
        x, y, w, h = label
        pad = h // 3
        mask[max(0, y - pad):y + h + pad, max(0, x - pad):x + w + pad] = 0
    size = gray.shape[::-1]
    return size, _normalize(gray, mask, COARSE_SIZE, 4), _normalize(gray, mask, FINE_SIZE, 10)


def _search(others, b):
    """
    Testa todos os deslocamentos (com sobreposição mínima) em cada ângulo e devolve o
    melhor encaixe de b sobre cada uma das outras fotos: [(matriz 2x3 em px da cópia
    pequena, clareza), ...].

    A clareza é a diferença de correlação para o segundo melhor encaixe. As outras são
    comparadas juntas para girar e transformar b uma vez só por ângulo.
    """
    img_b, mask_b = b
    h, w = img_b.shape
    shape = (cv2.getOptimalDFTSize(2 * h), cv2.getOptimalDFTSize(2 * w))

    def forward(values):
        return np.fft.rfft2(values, shape)

    spectra = [(forward(img), forward(img ** 2), forward(mask)) for img, mask in others]
    found = [[] for _ in others]

    def test(angle, targets):
        rotation = cv2.getRotationMatrix2D(((w - 1) / 2, (h - 1) / 2), angle, 1)
        rotated = cv2.warpAffine(img_b, rotation, (w, h))
        rotated_mask = cv2.warpAffine(mask_b, rotation, (w, h))
        fb, fb2, fmb = (np.conj(forward(v)) for v in (rotated, rotated ** 2, rotated_mask))
        for k in targets:
            fa, fa2, fma = spectra[k]
            overlap, cross, energy_a, energy_b = (
                np.fft.irfft2(v, shape) for v in (fma * fmb, fa * fb, fa2 * fmb, fma * fb2))
            score = np.where(overlap > MIN_OVERLAP * h * w,
                             cross / np.sqrt(np.maximum(energy_a * energy_b, 1)), -1)
            y, x = np.unravel_index(score.argmax(), score.shape)
            best = score[y, x]
            near_y, near_x = np.ix_(np.arange(y - 12, y + 13) % shape[0], np.arange(x - 12, x + 13) % shape[1])
            score[near_y, near_x] = -1
            matrix = rotation.copy()
            matrix[:, 2] += (x - shape[1] if x >= w else x, y - shape[0] if y >= h else y)
            found[k].append((best, angle, matrix, score.max()))

    for angle in range(-MAX_ANGLE, MAX_ANGLE + 1, 2):
        test(angle, range(len(others)))
    closer = {}         # Ângulos vizinhos do melhor de cada foto
    for k, options in enumerate(found):
        centre = max(options, key=lambda f: f[0])[1]
        for angle in (centre - 1, centre + 1):
            closer.setdefault(angle, []).append(k)
    for angle, targets in closer.items():
        test(angle, targets)

    results = []
    for options in found:
        best, angle, matrix, second = max(options, key=lambda f: f[0])
        second = max([second] + [f[0] for f in options if abs(f[1] - angle) > 3])
        results.append((matrix, float(best - second)))
    return results


def _refine(a, b, matrix):
    """
    Divide as fotos em blocos e acha, em cada um, o deslocamento que falta depois de
    aplicar a matriz. Retorna (pontos em a, pontos em b), em px da cópia grande, só com
    os blocos que concordam entre si.
    """
    (img_a, mask_a), (img_b, mask_b) = a, b
    h, w = img_a.shape
    for reach in (24, 8):
        warped = cv2.warpAffine(img_b, matrix, (w, h))
        warped_mask = cv2.warpAffine(mask_b, matrix, (w, h))
        points_a, points_w = [], []
        for y in range(reach, h - BLOCK - reach, BLOCK // 2):
            for x in range(reach, w - BLOCK - reach, BLOCK // 2):
                area = np.s_[y - reach:y + BLOCK + reach, x - reach:x + BLOCK + reach]
                block = img_a[y:y + BLOCK, x:x + BLOCK]
                if min(mask_a[y:y + BLOCK, x:x + BLOCK].mean(), warped_mask[area].mean()) < 0.9:
                    continue
                if block.std() < 0.3 or warped[area].std() < 0.3:
                    continue
                score = cv2.matchTemplate(warped[area], block, cv2.TM_CCOEFF_NORMED)
                _, peak, _, (px, py) = cv2.minMaxLoc(score)
                if peak < 0.3 or not (0 < px < 2 * reach and 0 < py < 2 * reach):
                    continue
                # Vértice da parábola em torno do pico: precisão menor que 1 px
                left, right = score[py, px - 1], score[py, px + 1]
                up, down = score[py - 1, px], score[py + 1, px]
                sx = (left - right) / (2 * (left - 2 * peak + right) - 1e-9)
                sy = (up - down) / (2 * (up - 2 * peak + down) - 1e-9)
                centre = np.array([x, y]) + (BLOCK - 1) / 2
                points_a.append(centre)
                points_w.append(centre + (px + sx - reach, py + sy - reach))
        if len(points_a) < MIN_BLOCKS:
            return None
        points_a = np.array(points_a)
        points_b = _apply(_invert(matrix), np.array(points_w))
        fitted, inliers = cv2.estimateAffinePartial2D(
            points_b, points_a, method=cv2.RANSAC, ransacReprojThreshold=2.0,
            maxIters=5000, confidence=0.999)
        if fitted is None or inliers.sum() < max(MIN_BLOCKS, 0.25 * len(points_a)):
            return None
        matrix = fitted
    keep = inliers.ravel().astype(bool)
    return points_a[keep], points_b[keep]


def _match(others, b):
    """
    Pontos em comum entre b e cada uma das outras fotos, em px originais: lista de
    (pontos na outra, pontos em b, clareza do encaixe), ou None onde elas não encaixam.
    """
    size, coarse_b, fine_b = b
    results = []
    for (_, _, fine_a), (matrix, clarity) in zip(others, _search([a[1] for a in others], coarse_b)):
        results.append(None)
        if clarity < MIN_CLARITY:
            continue
        ratio = FINE_SIZE / COARSE_SIZE
        # O centro do primeiro pixel é 0: a troca de escala é feita a partir da borda
        offset = (ratio - 1) / 2
        matrix[:, 2] = matrix[:, 2] * ratio + offset - matrix[:, :2] @ (offset, offset)
        points = _refine(fine_a, fine_b, matrix)
        if points is not None:
            factor = FINE_SIZE / max(size)
            results[-1] = (*((p + 0.5) / factor - 0.5 for p in points), clarity)
    return results


def _fit(a, b):
    """Rotação, translação e ampliação que melhor levam os pontos a para b (Umeyama)."""
    ca, cb = a.mean(axis=0), b.mean(axis=0)
    # Pontos como números complexos: multiplicar por um número é girar e ampliar
    za, zb = (a - ca) @ (1, 1j), (b - cb) @ (1, 1j)
    factor = np.vdot(za, zb) / np.vdot(za, za).real
    linear = np.array([[factor.real, -factor.imag], [factor.imag, factor.real]])
    return np.column_stack([linear, cb - linear @ ca])


def _apply(matrix, points):
    return points @ matrix[:, :2].T + matrix[:, 2]


def _compose(outer, inner):
    return np.column_stack([outer[:, :2] @ inner[:, :2], outer[:, :2] @ inner[:, 2] + outer[:, 2]])


def _invert(matrix):
    inverse = np.linalg.inv(matrix[:, :2])
    return np.column_stack([inverse, -inverse @ matrix[:, 2]])


def _largest_group(count, links):
    """Maior conjunto de fotos ligadas entre si pelos pares, em ordem."""
    group = list(range(count))
    for i, j in links:
        old, new = group[j], group[i]
        group = [new if g == old else g for g in group]
    biggest = max(group, key=group.count)
    return [k for k in range(count) if group[k] == biggest]


def _solve(count, reference, links, size):
    """
    Posições de todas as fotos a partir dos pares {(i, j): (pontos i, pontos j, clareza)}.
    Retorna (matrizes, pares usados).
    """
    # Posição inicial: parte da referência, sempre pelo encaixe mais claro
    matrices = [None] * count
    matrices[reference] = np.eye(2, 3)
    while True:
        options = [(clarity, i, j) for (i, j), (_, _, clarity) in links.items()
                   if (matrices[i] is None) != (matrices[j] is None)]
        if not options:
            break
        _, i, j = max(options)
        pi, pj, _ = links[i, j]
        if matrices[i] is None:
            matrices[i] = _compose(matrices[j], _fit(pi, pj))
        else:
            matrices[j] = _compose(matrices[i], _fit(pj, pi))

    # Um par que contradiz os encaixes mais claros é um encaixe falso
    def distances(i, j):
        pi, pj, _ = links[i, j]
        return np.hypot(*(_apply(matrices[i], pi) - _apply(matrices[j], pj)).T)

    used = [(i, j) for i, j in links if matrices[i] is not None
            and np.median(distances(i, j)) < 0.01 * max(size)]
    free = [i for i in range(count) if matrices[i] is not None and i != reference]
    if not free:
        return matrices, used

    # Ajuste conjunto. Com a referência fixa, o problema é linear em
    # x' = a x - b y + c;  y' = b x + a y + d, com pesos que descartam pontos ruins.
    centre, unit = np.array(size) / 2, max(size) / 2
    column = {i: 4 * k for k, i in enumerate(free)}
    blocks, targets = [], []
    for i, j in used:
        rows = np.zeros((2 * len(links[i, j][0]), 4 * len(free)))
        target = np.zeros(len(rows))
        for k, points, sign in ((i, links[i, j][0], 1), (j, links[i, j][1], -1)):
            x, y = ((points - centre) / unit).T
            if k == reference:
                target[0::2], target[1::2] = -sign * x, -sign * y
            else:
                c = column[k]
                rows[0::2, c], rows[0::2, c + 1], rows[0::2, c + 2] = sign * x, -sign * y, sign
                rows[1::2, c], rows[1::2, c + 1], rows[1::2, c + 3] = sign * y, sign * x, sign
        blocks.append(rows)
        targets.append(target)
    system, target = np.vstack(blocks), np.concatenate(targets)

    weights = np.ones(len(target))
    for _ in range(10):
        solution = np.linalg.lstsq(system * weights[:, None], target * weights, rcond=None)[0]
        error = np.hypot(*(system @ solution - target).reshape(-1, 2).T) * unit
        weights = np.repeat(1 / np.sqrt(1 + error ** 2), 2)
    for i in free:
        a, b, c, d = solution[column[i]:column[i] + 4]
        linear = np.array([[a, -b], [b, a]])
        matrices[i] = np.column_stack([linear, np.array([c, d]) * unit + centre - linear @ centre])
    return matrices, used


def compute_alignment(folder, progress=None):
    """
    Calcula o alinhamento sem alterar nenhum arquivo.

    A referência, que fica parada, é a primeira foto do maior grupo que encaixa entre si.

    Args:
        progress: função(feito, total) chamada a cada etapa; se devolver False, cancela
    """
    files = list_images(folder)
    if len(files) < 2:
        raise ValueError(tr("São necessárias pelo menos 2 imagens para alinhar."))
    earlier = [range(max(0, j - NEIGHBOURS), j) for j in range(1, len(files))]
    # Cada foto conta 1 na leitura e 3 na comparação, que demora mais
    total, done = 4 * len(files) - 3, 0

    def collect(results, weight):
        nonlocal done
        output = []
        for result in results:
            output.append(result)
            done += weight
            if progress and progress(done, total) is False:
                raise AlignmentCancelled()
        return output

    with ThreadPoolExecutor(max_workers=4) as pool:
        try:
            prepared = collect(pool.map(_prepare, files), 1)
            sizes = {photo[0] for photo in prepared}
            if len(sizes) > 1:
                raise ValueError(tr("As imagens têm tamanhos diferentes: {sizes}",
                                    sizes=", ".join(f"{w} x {h}" for w, h in sorted(sizes))))
            matches = collect(pool.map(
                lambda j: _match([prepared[i] for i in earlier[j - 1]], prepared[j]), range(1, len(files))), 3)
        except BaseException:
            pool.shutdown(cancel_futures=True)
            raise

    size = prepared[0][0]
    links = {(i, j): match for j, row in enumerate(matches, 1)
             for i, match in zip(earlier[j - 1], row) if match is not None}
    reference = _largest_group(len(files), links)[0]
    matrices, used = _solve(len(files), reference, links, size)

    blocks, errors = [0] * len(files), [0.0] * len(files)
    for k in range(len(files)):
        distances = [np.hypot(*(_apply(matrices[i], links[i, j][0]) - _apply(matrices[j], links[i, j][1])).T)
                     for i, j in used if k in (i, j)]
        if distances:
            blocks[k] = sum(map(len, distances))
            errors[k] = float(np.median(np.concatenate(distances)))
    return Alignment(files, size, reference, matrices, blocks, errors)


def _warp(img, matrix, size):
    if np.array_equal(matrix, np.eye(2, 3)):
        return img
    return cv2.warpAffine(img, matrix, size, flags=cv2.INTER_CUBIC, borderValue=0)


def common_area(alignment):
    """
    Maior retângulo (x, y, largura, altura) coberto por todas as fotos alinhadas.
    Retorna None se elas não têm área em comum.
    """
    width, height = alignment.size
    step = max(1, max(width, height) // 512)
    # Cantos de cada célula da grade; a célula vale se os 4 cantos estão em todas as fotos
    xs = np.append(np.arange(0, width - 1, step), width - 1)
    ys = np.append(np.arange(0, height - 1, step), height - 1)
    corners = np.stack(np.meshgrid(xs, ys), axis=-1).reshape(-1, 2).astype(float)
    inside = np.ones(len(corners), bool)
    for matrix in alignment.matrices:
        if matrix is not None and not np.array_equal(matrix, np.eye(2, 3)):
            # A interpolação cúbica usa 2 vizinhos de cada lado: mais perto da borda, escurece
            source = _apply(_invert(matrix), corners)
            inside &= ((source >= 1) & (source <= (width - 3, height - 3))).all(axis=1)
    inside = inside.reshape(len(ys), len(xs))
    cells = inside[:-1, :-1] & inside[1:, :-1] & inside[:-1, 1:] & inside[1:, 1:]

    # Maior retângulo em um histograma, linha por linha
    best, best_area = None, 0
    heights = np.zeros(cells.shape[1] + 1, int)
    for bottom in range(cells.shape[0]):
        heights[:-1] = np.where(cells[bottom], heights[:-1] + 1, 0)
        stack = []
        for right in range(len(heights)):
            left = right
            while stack and stack[-1][1] >= heights[right]:
                left, tall = stack.pop()
                if tall:
                    x0, x1, y0, y1 = xs[left], xs[right], ys[bottom + 1 - tall], ys[bottom + 1]
                    area = (x1 - x0 + 1) * (y1 - y0 + 1)
                    if area > best_area:
                        best_area = area
                        best = tuple(int(v) for v in (x0, y0, x1 - x0 + 1, y1 - y0 + 1))
            stack.append((left, heights[right]))
    return best


def apply_alignment(alignment, crop=None, progress=None):
    """
    Troca as fotos pelas alinhadas. As que não puderam ser alinhadas ficam na posição original.
    Todas são lidas antes da primeira troca: se alguma não abre, nada muda.

    Args:
        crop: (x, y, largura, altura) a manter em todas as fotos, ou None
        progress: função(feitas, total)
    """
    for file in alignment.files:
        photos.info(file)

    def process(item):
        path, matrix = item
        img = photos.read(path)
        if matrix is not None:
            img = _warp(img, matrix, alignment.size)
        if crop:
            x, y, w, h = crop
            img = img[y:y + h, x:x + w]
        photos.write(path, img)

    photos.for_each(zip(alignment.files, alignment.matrices), process, progress)


def overlay(path_a, path_b, matrix_a=None, matrix_b=None, size=1024):
    """
    Sobrepõe duas fotos para conferência: a em vermelho, b em ciano (imagem RGB).
    Onde as duas coincidem, o resultado fica cinza.
    """
    layers = []
    for path, matrix in ((path_a, matrix_a), (path_b, matrix_b)):
        gray = read_gray8(path)
        full = gray.shape[::-1]
        if matrix is not None:
            gray = _warp(gray, matrix, full)
        factor = min(1.0, size / max(full))
        gray = cv2.resize(gray, None, fx=factor, fy=factor, interpolation=cv2.INTER_AREA)
        # Mesma faixa de brilho nas duas: a cor deve indicar só diferença de posição
        low, high = np.percentile(gray[gray > 0], (5, 95)) if gray.any() else (0, 1)
        layers.append(np.clip((gray - low) * (200 / max(high - low, 1)) + 20, 0, 255).astype(np.uint8))
    a, b = layers
    return np.dstack([a, b, b])
