import cv2
import numpy as np
import pytest

import alignment as al
from scale_bar import find_scale_bar

WIDTH, HEIGHT = 1000, 750
# Movimento da amostra em cada foto: dx, dy, graus, ampliação
MOVES = [(0, 0, 0, 1), (40, -25, 2, 1), (-60, 30, -3, 1.015), (15, 90, 1, 1), (-30, -70, 6, 1)]


def sample(seed=0):
    """Amostra maior que a foto, com manchas de vários tamanhos."""
    rng = np.random.default_rng(seed)
    image = np.zeros((1400, 1700), np.float32)
    for sigma in (2, 6, 20):
        noise = cv2.GaussianBlur(rng.standard_normal(image.shape).astype(np.float32), (0, 0), sigma)
        image += noise / noise.std()
    return np.clip(130 + 25 * image, 0, 240).astype(np.uint8)


def draw_label(photo):
    """Etiqueta branca com uma barra de 100 px, na mesma posição em toda foto."""
    cv2.rectangle(photo, (860, 690), (979, 734), 255, -1)
    cv2.putText(photo, '100 um', (875, 712), cv2.FONT_HERSHEY_SIMPLEX, .6, 0, 2)
    photo[722:726, 870:970] = 0


def photograph(image, move):
    """Foto da amostra deslocada, e a matriz que leva a foto de volta à posição zero."""
    dx, dy, angle, factor = move
    matrix = cv2.getRotationMatrix2D((850, 700), angle, factor)
    matrix[:, 2] += (dx - 350, dy - 325)
    photo = cv2.warpAffine(image, matrix, (WIDTH, HEIGHT), flags=cv2.INTER_CUBIC)
    origin = cv2.getRotationMatrix2D((850, 700), 0, 1)
    origin[:, 2] += (-350, -325)
    return photo, al._compose(origin, al._invert(matrix))


@pytest.fixture
def stack(tmp_path):
    folder = tmp_path / 'stack'
    folder.mkdir()
    rng, truth = np.random.default_rng(1), []
    for i, move in enumerate(MOVES):
        photo, back = photograph(sample(), move)
        # Brilho, contraste e ruído diferentes em cada foto
        photo = np.clip(photo * (1 - .1 * i) + 12 * i + rng.normal(0, 6, photo.shape), 0, 245).astype(np.uint8)
        draw_label(photo)
        cv2.imwrite(str(folder / f'{i:02}.png'), photo)
        truth.append(back)
    return folder, truth


def corner_error(found, expected):
    corners = np.array([[0, 0], [WIDTH, 0], [0, HEIGHT], [WIDTH, HEIGHT]], float)
    return np.abs(al._apply(found, corners) - al._apply(expected, corners)).max()


def test_recupera_o_movimento_conhecido(stack):
    folder, truth = stack
    result = al.compute_alignment(folder)
    assert result.reference == 0 and not result.failed
    for found, expected in zip(result.matrices, truth):
        assert corner_error(found, expected) < 1


def test_foto_de_outra_amostra_nao_e_alinhada(stack):
    folder, truth = stack
    photo, _ = photograph(sample(seed=9), MOVES[0])
    draw_label(photo)
    cv2.imwrite(str(folder / '00.png'), photo)
    before = (folder / '00.png').read_bytes()
    result = al.compute_alignment(folder)
    assert result.failed == ['00.png']
    assert result.reference == 1
    al.apply_alignment(result)
    np.testing.assert_array_equal(cv2.imdecode(np.frombuffer(before, np.uint8), 0),
                                  cv2.imread(str(folder / '00.png'), 0))


def test_aplicar_com_recorte_nao_deixa_borda_preta(stack):
    folder, _ = stack
    for file in folder.iterdir():  # Fotos sem nenhum pixel escuro
        cv2.imwrite(str(file), np.maximum(cv2.imread(str(file), 0), 40))
    result = al.compute_alignment(folder)
    x, y, w, h = crop = al.common_area(result)
    assert w * h > 0.5 * WIDTH * HEIGHT
    al.apply_alignment(result, crop)
    photos = [cv2.imread(str(f), cv2.IMREAD_UNCHANGED) for f in al.list_images(folder)]
    assert {p.shape for p in photos} == {(h, w)}
    # A interpolação cúbica escurece um pouco só em volta do texto da etiqueta
    borders = [np.concatenate([p[0], p[-1], p[:, 0], p[:, -1]]) for p in photos]
    assert min(b.min() for b in borders) > 10
    assert max((p < 10).mean() for p in photos) < 0.001
    # Depois de aplicado, não sobra movimento
    again = al.compute_alignment(folder)
    assert max(abs(v) for i in range(5) for v in again.movement(i)[:2]) < 0.5


def test_calcular_nao_altera_arquivos_e_pode_ser_cancelado(stack):
    folder, _ = stack
    before = {f.name: f.read_bytes() for f in folder.iterdir()}
    with pytest.raises(al.AlignmentCancelled):
        al.compute_alignment(folder, lambda done, total: done < 3)
    al.compute_alignment(folder)
    assert before == {f.name: f.read_bytes() for f in folder.iterdir()}


def test_cor_e_16_bits_sao_mantidos(tmp_path):
    for i, move in enumerate(MOVES[:2]):
        photo, _ = photograph(sample(), move)
        photo = cv2.merge([photo, photo // 2, photo // 3]).astype(np.uint16) * 16
        cv2.imwrite(str(tmp_path / f'{i}.png'), photo)
    al.apply_alignment(al.compute_alignment(tmp_path))
    photo = cv2.imread(str(tmp_path / '1.png'), cv2.IMREAD_UNCHANGED)
    assert photo.dtype == np.uint16 and photo.shape == (HEIGHT, WIDTH, 3) and photo.max() > 255


def test_tamanhos_diferentes_avisam(tmp_path):
    cv2.imwrite(str(tmp_path / '0.png'), np.zeros((50, 60), np.uint8))
    cv2.imwrite(str(tmp_path / '1.png'), np.zeros((50, 70), np.uint8))
    with pytest.raises(ValueError, match='tamanhos diferentes'):
        al.compute_alignment(tmp_path)


def test_imagens_lisas_nao_encaixam(tmp_path):
    for i in range(3):
        cv2.imwrite(str(tmp_path / f'{i}.png'), np.full((300, 400), 120, np.uint8))
    assert len(al.compute_alignment(tmp_path).failed) == 2


def test_barra_de_escala():
    photo, _ = photograph(sample(), MOVES[0])
    assert find_scale_bar(photo) is None
    draw_label(photo)
    assert find_scale_bar(photo) == ((870, 724), (970, 724))


def test_barra_encostada_no_escuro():
    """Etiqueta quase na borda de uma foto escura: a barra não continua no que está ao lado dela."""
    photo = np.full((1536, 2048), 12, np.uint8)
    photo[1431:1499, 1870:2042] = 255
    photo[1440:1465, 1890:2020:12] = 0
    photo[1485:1488, 1871:2041] = 0
    for x in (1871, 2039):
        photo[1475:1498, x:x + 2] = 0
    (x0, y0), (x1, y1) = find_scale_bar(photo)
    assert y0 == y1 and x1 - x0 == pytest.approx(171, abs=1.5)


# Ampliação e ajuste manual

def test_matriz_e_movimento_sao_inversos():
    movement = (12.5, -7, 20, 1.05)
    assert al.movement_of(al.matrix_of(movement, (WIDTH, HEIGHT)), (WIDTH, HEIGHT)) == pytest.approx(movement)


def test_sem_correcao_de_ampliacao(stack):
    folder, truth = stack
    result = al.compute_alignment(folder)
    assert result.zooms[2] == pytest.approx(1 / 1.015, abs=.001)
    assert result.different_zooms() == [2]
    fixed = al.without_zoom(result)
    assert [fixed.movement(i)[3] for i in range(5)] == pytest.approx([1] * 5)
    assert fixed.zooms == result.zooms
    # As outras fotos não são puxadas pela que tem outro tamanho
    for i in (0, 1, 3, 4):
        assert corner_error(fixed.matrices[i], truth[i]) < 1.5
    # O que sobra fica repartido: perto de zero no centro e no máximo o previsto na borda
    corners = np.array([[0, 0], [WIDTH, 0], [0, HEIGHT], [WIDTH, HEIGHT], [WIDTH / 2, HEIGHT / 2]], float)
    left = np.hypot(*(al._apply(fixed.matrices[2], corners) - al._apply(truth[2], corners)).T)
    assert left[4] < 3 and 5 < left[:4].max() < result.leftover(2) + 3
    assert fixed.errors[2] > result.errors[2]


def test_encaixe_a_partir_de_uma_posicao_proxima(tmp_path):
    """Um giro de 40 graus está fora da busca automática, e o ajuste à mão chega nele."""
    truth = []
    for i, move in enumerate(((0, 0, 0, 1), (20, -10, 40, 1.01))):
        photo, back = photograph(sample(), move)
        cv2.imwrite(str(tmp_path / f'{i}.png'), photo)
        truth.append(back)
    assert al.compute_alignment(tmp_path).failed
    files, size = al.list_images(tmp_path), (WIDTH, HEIGHT)
    dx, dy, angle, zoom = al.movement_of(truth[1], size)
    near = al.matrix_of((dx + 9, dy - 8, angle + .5, 1), size)
    matrix, regions = al.fit_from(*files, truth[0], near)
    assert regions > 30 and corner_error(matrix, truth[1]) < 1
    assert al.movement_of(al.fit_from(*files, truth[0], near, zoom=False)[0], size)[3] == pytest.approx(1)
    assert al.fit_from(*files, truth[0], al.matrix_of((dx + 300, dy, angle, 1), size)) is None


def test_encaixe_por_pontos():
    matrix = al.matrix_of((30, -12, 8, 1.03), (WIDTH, HEIGHT))
    points = np.array([[100, 80], [900, 200], [400, 700]], float)
    np.testing.assert_allclose(al.fit_points(points, al._apply(matrix, points)), matrix, atol=1e-6)
    rigid = al.fit_points(points, al._apply(matrix, points), zoom=False)
    assert al.movement_of(rigid, (WIDTH, HEIGHT))[2:] == pytest.approx((8, 1))
