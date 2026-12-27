"""
Figuras dos testes de confiabilidade, feitas com os mesmos dados e as mesmas medições.

Uso: python benchmarks/reliability_figures.py PASTA_NIST PASTA_CELULAS SAIDA [figura ...]

As duas pastas são as de public_data_study.py. A do NIST precisa ter também resultado.md, com o que
aquele estudo escreveu, secoes.npz, gravado por sectioning_study.py, e fiji.npz, gravado por
fiji_comparison.py. Precisa de matplotlib, pyvista
e scikit-image.
"""
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / 'tests'), str(ROOT / 'benchmarks')]

import cv2
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np
from matplotlib import font_manager
from matplotlib.lines import Line2D
from matplotlib.ticker import FuncFormatter
from scipy import ndimage

import defects_study
import public_data_study as public
import reliability_study as study
import sectioning_study as sectioning
from depth_processing import thicknesses
from exporting import pore_mesh
from known_defects import crack, lack_of_fusion
from known_shapes import DARK, LIGHT, SHAPES, boolean_spheres, camera, irregular_positions, photographs
from photos import to_uint8
from pores import Settings, analyse

for file in (ROOT / 'assets' / 'fontes').glob('*.ttf'):
    font_manager.fontManager.addfont(str(file))
SURFACE, INK, SOFT, GRID = '#ffffff', '#191919', '#666666', '#e7e7e7'
BLUE, ORANGE, AQUA, YELLOW = '#257de0', '#f47230', '#00b894', '#f2a600'
OBJECTS = (BLUE, ORANGE, AQUA, YELLOW, '#ee7fac', '#008a17', '#6a4ce2', '#ec4647')      # Um objeto de cada cor, em rodízio
plt.rcParams.update({'font.family': 'Schibsted Grotesk', 'font.size': 11, 'text.color': INK, 'axes.labelcolor': SOFT,
                     'xtick.color': SOFT, 'ytick.color': SOFT, 'figure.facecolor': SURFACE, 'axes.facecolor': SURFACE,
                     'axes.edgecolor': GRID, 'savefig.dpi': 200})
EVERYTHING = dict(skip_marks=False, skip_outside=False)


def number(value, digits=0):
    return f"{value:,.{digits}f}".replace(',', ' ').replace('.', ',')


def panels(count, size, title, note, bottom=0.12, top=0.80):
    figure, axes = plt.subplots(1, count, figsize=size, squeeze=False)
    figure.subplots_adjust(left=0.03, right=0.97, bottom=bottom, top=top, wspace=0.06)
    figure.text(0.03, 0.955, title, fontsize=16, fontweight='bold', va='top')
    figure.text(0.03, 0.03, note, fontsize=10, color=SOFT, va='bottom')
    for ax in axes[0]:
        ax.set_axis_off()
    return figure, axes[0]


def outline(ax, mask, color, width=1.3):
    if mask.any():
        ax.contour(np.pad(mask, 0).astype(float), [0.5], colors=[color], linewidths=width)


def legend(figure, items, y=0.87):
    figure.legend([Line2D([], [], color=c, lw=2.5) for c, _ in items], [t for _, t in items], loc='upper left',
                  bbox_to_anchor=(0.022, y), ncol=len(items), frameon=False, fontsize=11)


def nist_photo(folder):
    """Uma fatia da tomografia, com cada poro do gabarito marcado como achado ou perdido."""
    first, last = 380, 620
    truth, scan = (public.read_slices(folder / f)[first:last].copy() for f in ('gt.zip', 'r3.zip'))
    label, count = ndimage.label((truth > 0) & (truth < public.SOLID), np.ones((3, 3, 3)))
    result = analyse(scan, np.ones(len(scan)), (1, 1), Settings(123))
    measured = np.stack([result.labels(i) > 0 for i in range(len(scan))])
    found = np.bincount(label.ravel(), measured.ravel(), minlength=count + 1) > 0
    # Só poros inteiros: os 60 cortes de cada ponta ficam fora do desenho
    inner = np.s_[60:-60]
    size = 420
    lost = (label[inner] > 0) & ~found[label[inner]]
    window = max(((y, x) for y in range(150, 960 - size - 150, 30) for x in range(150, 960 - size - 150, 30)),
                 key=lambda p: np.unique(label[inner][:, p[0]:p[0] + size, p[1]:p[1] + size][lost[:, p[0]:p[0] + size, p[1]:p[1] + size]]).size)
    area = (inner, slice(window[0], window[0] + size), slice(window[1], window[1] + size))
    ids = label[area]
    hit, missed = ((ids > 0) & found[ids]).any(0), ((ids > 0) & ~found[ids]).any(0)
    figure, axes = panels(3, (13, 5.6), "Tomografia do NIST: o Rec3D acha os poros, menos os menores",
                          f"{len(ids)} fatias sobrepostas, mostrando o tom mais escuro de cada ponto. "
                          "Tomografia simulada do NIST (doi.org/10.18434/mds2-2846), limiar 123.", bottom=0.10, top=0.78)
    legend(figure, [(BLUE, "poro que o Rec3D achou"), (ORANGE, "poro que ficou de fora")], 0.90)
    for ax, title in zip(axes, ("Gabarito", "Tomografia com ruído", "O que o Rec3D mediu")):
        ax.set_title(title, fontsize=12, color=SOFT, loc='left')
    axes[0].imshow(np.where(((ids > 0)).any(0), 20, 215), cmap='gray', vmin=0, vmax=255)
    axes[1].imshow(scan[area].min(0), cmap='gray', vmin=0, vmax=255)
    axes[2].imshow(np.where(measured[area].any(0), 20, 215), cmap='gray', vmin=0, vmax=255)
    for ax in axes:
        outline(ax, hit, BLUE)
        outline(ax, missed, ORANGE, 1.8)
    names = np.unique(ids[ids > 0])
    print('achados', found[names].sum(), 'perdidos', (~found[names]).sum())
    return figure


def nist_error(folder):
    """Erro mediano no volume por diâmetro, das tabelas de public_data_study.py (dados-publicos.md)."""
    rows = [[c.strip() for c in line.strip('| \r\n').split('|')] for line in open(folder / 'resultado.md', encoding='utf-8') if line.startswith('| ')]
    rows = [r for r in rows if r[0].isdigit()]
    column = 8      # Tomografia 3, sem filtro: achados e erro
    data = [(int(r[0]), int(r[column]), None if r[column + 1] == '-' else float(r[column + 1].strip('%'))) for r in rows]
    figure, ax = plt.subplots(figsize=(10, 5.6))
    figure.subplots_adjust(left=0.09, right=0.96, bottom=0.17, top=0.80)
    figure.text(0.03, 0.955, "Quanto menor o poro na foto, mais o volume sai abaixo do real", fontsize=16, fontweight='bold', va='top')
    figure.text(0.03, 0.88, "Erro mediano no volume, 20 poros de cada tamanho, tomografia do NIST com menos ruído", color=SOFT, va='top')
    points = [(d, e) for d, _, e in data if e is not None]
    ax.axhline(0, color=SOFT, lw=1)
    ax.plot(*zip(*points), color=BLUE, lw=2, marker='o', ms=8, mec=SURFACE, mew=1.5, clip_on=False)
    for d, e in points:
        if d in (9, 11, 15, 23, 41):
            below = d >= 23
            ax.annotate(f"−{-e:.0f}%", (d, e), (0, -20) if below else (10, -12), textcoords='offset points',
                        ha='center' if below else 'left', fontweight='bold')
    ax.axvspan(0, 6, color='#f0efec', lw=0)
    ax.text(3, -50, "1 a 5 px:\nnenhum\nfoi achado", ha='center', va='center', color=SOFT)
    ax.set(xlim=(0, 42), ylim=(-100, 5), xlabel="Diâmetro do poro na foto (px)")
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:.0f}%".replace('-', '−')))
    ax.grid(axis='y', color=GRID, lw=0.8)
    ax.set_axisbelow(True)
    ax.spines[['top', 'right', 'left']].set_visible(False)
    ax.tick_params(length=0)
    return figure


def shapes(_):
    """Superfície medida de cada forma, com o volume exato e o medido."""
    figure, axes = panels(5, (14, 5), "Formas com volume conhecido, cortadas em 40 fotos com passos irregulares",
                          "Superfície montada pelo Rec3D. Uma foto a cada altura, com espessuras em Média central. Volumes em unidades arbitrárias.", bottom=0.22, top=0.82)
    for ax, (name, make) in zip(axes, SHAPES.items()):
        shape = make()
        positions = irregular_positions(shape.height, 40, np.random.default_rng(1))
        result = analyse(photographs(shape, positions, 0.5), thicknesses(positions, 'centerAvg'), (0.5, 0.5),
                         Settings(110, min_voxels=1, **EVERYTHING))
        render(ax, result, single=True)
        measured = result.pores['volume'].sum()
        error = 100 * (measured / shape.volume - 1)
        written = "menos de 0,1%" if abs(error) < 0.1 else f"{error:+.1f}%".replace('.', ',')
        ax.set_title(name.capitalize(), fontsize=12, fontweight='bold')
        ax.text(0.5, -0.03, f"exato: {number(shape.volume)}\nmedido: {number(measured)}\nerro: {written}", transform=ax.transAxes, ha='center', va='top', linespacing=1.5)
    return figure


def tilt(_):
    """Material todo inclinado, visto de lado, antes e depois do alinhamento."""
    rng = np.random.default_rng(0)
    layers, size, shift = 10, 700, 6
    volume = np.full((layers, size, size), LIGHT, np.uint8)
    centres, radii = rng.uniform(-60, size, (110, 2)), rng.uniform(6, 16, 110)
    y, x = np.mgrid[:size, :size]
    marks = ((180, 180), (520, 180), (180, 520), (520, 520))
    for k in range(layers):
        for (cx, cy), r in zip(centres, radii):
            cv2.circle(volume[k], (round(cx + k * shift), round(cy)), round(r), DARK, -1)
        for cx, cy in marks:
            volume[k][np.abs(x - cx) + np.abs(y - cy) < 50 - 2 * k] = DARK
    photos = camera(volume, 1, 6, 0)
    result = study._align(photos)
    assert not result.failed
    aligned = np.stack([cv2.warpAffine(p, m, (size, size), borderValue=LIGHT) for p, m in zip(photos, result.matrices)])
    row = 350       # Longe das indentações
    figure, axes = plt.subplots(2, 1, figsize=(12, 5.4))
    figure.subplots_adjust(left=0.03, right=0.97, bottom=0.12, top=0.80, hspace=0.45)
    figure.text(0.03, 0.955, "Se tudo inclina para o mesmo lado, o alinhamento endireita o material", fontsize=16, fontweight='bold', va='top')
    figure.text(0.03, 0.03, "Material simulado, inclinado 45°, com 4 indentações em cada foto (fora deste corte). Cada faixa é uma foto.",
                fontsize=10, color=SOFT)
    for ax, data, title in ((axes[0], photos, "Como o material é, visto de lado"), (axes[1], aligned, "Depois do alinhamento automático")):
        ax.imshow(data[:, row, 60:560], cmap='gray', vmin=0, vmax=255, aspect=6, interpolation='nearest')
        ax.set_title(title, loc='left', fontsize=12, color=SOFT)
        ax.set_axis_off()
    print('empurrão por foto', [round(result.movement(k)[0], 1) for k in range(layers)])
    return figure


def coins(_):
    """A mesma contagem na foto crua e com o fundo corrigido."""
    from skimage import data
    photo = data.coins()
    background = cv2.GaussianBlur(cv2.morphologyEx(photo, cv2.MORPH_OPEN, np.ones((75, 75), np.uint8)), (0, 0), 25)
    figure, axes = panels(2, (12, 5.8), "Fundo desigual engana o limiar: são 24 moedas",
                          "Foto pública coins, do scikit-image. O fundo foi corrigido fora do programa, só para este teste.", top=0.77)
    for ax, image, title in ((axes[0], photo, "Foto crua"), (axes[1], cv2.subtract(photo, background), "Com o fundo corrigido")):
        result = analyse(cv2.medianBlur(image, 7)[None], [1], (1, 1), Settings(70, bright=True, min_voxels=400, **EVERYTHING))
        ax.imshow(image, cmap='gray')
        label = result.labels(0)
        for i in range(1, len(result) + 1):
            outline(ax, label == i, ORANGE, 1.6)
        ax.set_title(f"{title}, limiar 70: {len(result)} objetos", loc='left', fontsize=12, color=SOFT)
    legend(figure, [(ORANGE, "contorno de cada objeto contado")], 0.905)
    return figure


def cells(folder):
    """Núcleos vistos de cima: uma cor por objeto que o programa contou."""
    figure, axes = panels(2, (12, 5.6), "Objetos encostados contam como um só: são 20 núcleos em cada volume",
                          "Vista de cima. Cada cor é um objeto contado pelo Rec3D; as cores se repetem. "
                          "Conjunto BBBC024v1, Broad Bioimage Benchmark Collection (CC BY 3.0).")
    palette = np.array([[int(c[i:i + 2], 16) for i in (1, 3, 5)] for c in OBJECTS], np.uint8)
    for ax, (subset, title) in zip(axes, (('c00_highSNR', "Separados"), ('c75_highSNR', "Encostados"))):
        measured = []
        with zipfile.ZipFile(folder / f'BBBC024_v1_{subset}_images_TIFF.zip') as package:
            for name in sorted(n for n in package.namelist() if Path(n).name.startswith('image-final'))[:6]:
                volume = to_uint8(public.read_pages(package, name))
                threshold = int(cv2.threshold(volume.reshape(len(volume), -1), 0, 255, cv2.THRESH_OTSU)[0]) + 1
                measured.append((volume, analyse(volume, np.full(len(volume), public.VOXEL), (public.VOXEL,) * 2,
                                                 Settings(threshold, bright=True, min_voxels=2000))))
        counts = [len(result) for _, result in measured]
        # O volume mais parecido com a média, para não mostrar o melhor nem o pior caso
        volume, result = measured[int(np.argmin(np.abs(np.array(counts) - np.mean(counts))))]
        print(subset, counts)
        top = np.zeros(volume.shape[1:], np.int32)
        for i in range(len(volume)):
            labels = result.labels(i)
            top = np.where(top, top, labels)
        image = np.full((*top.shape, 3), 245, np.uint8)
        shade = 0.55 + 0.45 * volume.max(axis=0) / volume.max()
        image[top > 0] = (palette[(top[top > 0] - 1) % len(palette)] * shade[top > 0][:, None]).astype(np.uint8)
        ax.imshow(image)
        ax.set_title(f"{title}: contou {len(result)} (média de {len(counts)} volumes: {number(np.mean(counts), 1)})", loc='left', fontsize=12, color=SOFT)
    return figure


def treatments(_):
    """O que a mediana faz com poros de 10 px."""
    clean = boolean_spheres(np.random.default_rng(3), .05, 5 * 4, 360 * 4, np.zeros(1))
    truth = cv2.resize(clean[0], (360, 360), interpolation=cv2.INTER_AREA)
    photo = camera(truth[None], 1.0, 12, 3)[0]
    crop = np.s_[100:260, 100:260]
    figure, axes = panels(4, (14, 4.9), "Filtro grande demais apaga os poros",
                          "Material simulado com poros esféricos de 10 px de diâmetro. Porosidade desta foto, com limiar 110.", top=0.74)
    legend(figure, [(BLUE, "tamanho real do poro"), (ORANGE, "o que o Rec3D mede")], 0.90)
    for ax, size in zip(axes, (0, 3, 5, 9)):
        image = cv2.medianBlur(photo, size) if size else photo
        ax.imshow(image[crop], cmap='gray', vmin=0, vmax=255)
        outline(ax, truth[crop] < 110, BLUE, 1.6)
        outline(ax, image[crop] < 110, ORANGE, 1.4)
        value = 100 * np.mean(image < 110)
        ax.set_title(f"{f'Mediana {size}' if size else 'Sem filtro'}: {number(value, 1)}%", loc='left', fontsize=12, color=SOFT)
    figure.text(0.97, 0.875, f"valor certo: {number(100 * np.mean(clean == DARK), 1)}%", ha='right', va='top', fontweight='bold')
    return figure


def render(ax, result, view=(1, -1.6, 0.7), zoom=1.25, size=(700, 700), single=False):
    """Desenha em 3D os objetos medidos, cada um de uma cor (ou todos iguais)."""
    import pyvista as pv
    plotter = pv.Plotter(off_screen=True, window_size=size)
    plotter.set_background(SURFACE)
    largest_first = np.argsort(-result.pores['volume'], kind='stable') + 1
    groups = [[]] if single else [[i for i in largest_first if i != chosen] for chosen in largest_first]
    for k, others in enumerate(groups):
        plotter.add_mesh(pore_mesh(result, others)[0], color=OBJECTS[k % len(OBJECTS)], ambient=0.3, diffuse=0.7)
    plotter.view_vector(view, (0, 0, 1))
    plotter.camera.zoom(zoom)
    ax.imshow(plotter.screenshot(return_img=True))
    plotter.close()


def cracks_3d(_):
    """A mesma trinca com quatro aberturas."""
    figure, axes = panels(4, (14, 5), "Trinca fina e inclinada se parte em pedaços na contagem",
                          "Trinca simulada, a 30° do plano das fotos, com 120 px de diâmetro e uma foto a cada 4 px. Cada cor é um objeto contado; as cores se repetem.",
                          bottom=0.24, top=0.82)
    for ax, opening in zip(axes, (2, 3, 4, 6)):
        rng = np.random.default_rng(3)
        defect = crack(rng, opening, 30)
        result = defects_study.measure(*defects_study.photograph(defect, defects_study.STEP, rng))
        render(ax, result, zoom=1.4)
        ax.set_title(f"Abertura de {opening} px", fontsize=12, fontweight='bold')
        count, share = len(result), 100 * result.pores['volume'].sum() / defect.volume
        ax.text(0.5, -0.03, f"{count} objeto{'s' * (count > 1)}\nvolume medido: {number(share)}% do real", transform=ax.transAxes,
                ha='center', va='top', linespacing=1.5)
    return figure


def cracks_chart(_):
    """Volume e número de pedaços conforme a abertura."""
    data = defects_study.cracks()
    figure, axes = plt.subplots(1, 2, figsize=(12, 5.4))
    figure.subplots_adjust(left=0.07, right=0.97, bottom=0.20, top=0.73, wspace=0.18)
    figure.text(0.03, 0.955, "O volume da trinca sai certo a partir de 3 px de abertura", fontsize=16, fontweight='bold', va='top')
    figure.text(0.03, 0.03, f"Trincas simuladas, {defects_study.REPEATS} de cada, uma foto a cada 4 px, com desfoque e ruído. "
                "Abaixo de 100%, falta volume; acima de 1 objeto, a trinca se partiu.", fontsize=10, color=SOFT)
    colors = dict(zip(defects_study.TILTS, (BLUE, ORANGE, AQUA, YELLOW)))
    legend(figure, [(c, defects_study.NAMES[t][0].upper() + defects_study.NAMES[t][1:]) for t, c in colors.items()], 0.90)
    for tilt, color in colors.items():
        for ax, k, factor in ((axes[0], 0, 100), (axes[1], 2, 1)):
            ax.plot(defects_study.OPENINGS, [factor * data[o, tilt][k] for o in defects_study.OPENINGS], color=color, lw=2, marker='o', ms=8,
                    mec=SURFACE, mew=1.5, clip_on=False)
    for ax, title in zip(axes, ("Volume medido, em % do real", "Em quantos objetos a trinca foi contada (mediana)")):
        ax.set_title(title, loc='left', fontsize=12, color=SOFT)
        ax.set(xlim=(0, 10.3), xlabel="Abertura da trinca na foto (px)", xticks=defects_study.OPENINGS)
        ax.grid(axis='y', color=GRID, lw=0.8)
        ax.set_axisbelow(True)
        ax.spines[['top', 'right', 'left']].set_visible(False)
        ax.tick_params(length=0)
    axes[0].set_ylim(0, 105)
    axes[0].yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:.0f}%"))
    axes[1].set_ylim(0, 14)
    return figure


def fusion_3d(_):
    """O mesmo vazio cortado em mais e mais fatias."""
    figure, axes = panels(4, (14, 5), "Falta de fusão: com 5 fatias, o volume já fica perto do real",
                          "Vazio simulado, achatado e ondulado, a 45° do plano das fotos, sem pó solto dentro. Cada cor é um objeto contado.\n"
                          f"“95% dos erros” vem de {defects_study.FUSION_REPEATS} vazios diferentes em cada caso.", bottom=0.29, top=0.82)
    data = defects_study.fusion()
    for ax, slices in zip(axes, defects_study.SLICES):
        rng = np.random.default_rng(8)
        defect = lack_of_fusion(rng, 45)
        result = defects_study.measure(*defects_study.photograph(defect, 2 * defect.reach[2] / slices, rng))
        render(ax, result, zoom=1.4)
        ax.set_title(f"{slices} fatias", fontsize=12, fontweight='bold')
        limit = 100 * np.quantile(np.abs(data[slices, 45][0]), .95)
        error = f"{100 * (result.pores['volume'].sum() / defect.volume - 1):+.1f}%".replace('.', ',').replace('-', '−')
        ax.text(0.5, -0.03, f"erro neste: {error}\n95% dos erros: até {number(limit)}%", transform=ax.transAxes, ha='center', va='top', linespacing=1.5)
    return figure


def sectioning_steps(_):
    """Uma amostra simulada, da foto torta ao volume."""
    sample = sectioning.Sample(0)
    last = len(sectioning.STAGES) - 1
    raw = sample.photos(last)
    result, treated, to_result = sectioning.reconstruct(sample, last)
    truth = sample.truth(sectioning.analysed_area(sample, result, to_result))
    figure, axes = plt.subplots(2, 3, figsize=(14, 8.4))
    figure.subplots_adjust(left=0.03, right=0.97, bottom=0.07, top=0.85, wspace=0.05, hspace=0.14)
    figure.text(0.03, 0.965, "Seccionamento completo, simulado: das fotos ao volume", fontsize=16, fontweight='bold', va='top')
    figure.text(0.03, 0.915, f"Porosidade real: {number(100 * truth, 2)}%.  Medida pelo Rec3D: {number(100 * result.summary()['porosity'], 2)}%.", va='top')
    figure.text(0.03, 0.02, "Material simulado, com poros de gás, falta de fusão, trincas e duas indentações Vickers. 15 fotos, com passo médio de 2 μm.",
                fontsize=10, color=SOFT)
    for ax, photo, title in ((axes[0, 0], raw[3], "Foto 4, como sairia do microscópio"), (axes[0, 1], raw[10], "Foto 11: outra posição e outra luz"),
                             (axes[1, 0], treated[3], "Foto 4, com a luz corrigida e alinhada"), (axes[1, 1], treated[10], "Foto 11, no mesmo lugar")):
        ax.imshow(photo, cmap='gray', vmin=0, vmax=255)
        ax.set_title(title, loc='left', fontsize=12, color=SOFT)
    axes[0, 2].imshow(treated[10], cmap='gray', vmin=0, vmax=255)
    label = result.labels(10)
    outline(axes[0, 2], label > 0, BLUE, 1)
    for corners in result.marks:
        axes[0, 2].plot(*np.vstack([corners, corners[:1]]).T, color=ORANGE, lw=0.8)
    axes[0, 2].set_xlim(0, treated.shape[2])
    axes[0, 2].set_ylim(treated.shape[1], 0)
    axes[0, 2].set_title("Azul: medido. Laranja: área das indentações", loc='left', fontsize=12, color=SOFT)
    render(axes[1, 2], result, (0.5, -1.2, 1.1), 1.5, (1300, 940), single=True)
    axes[1, 2].set_title("Os defeitos em 3D", loc='left', fontsize=12, color=SOFT)
    for ax in axes.flat:
        ax.set_axis_off()
    return figure


def sectioning_error(folder):
    """Erro de cada amostra em cada situação, e o que faz um limiar errado."""
    saved = np.load(folder / 'secoes.npz')
    data, offsets = saved['data'], 100 * saved['offsets']
    figure, axes = plt.subplots(1, 2, figsize=(13, 5.8), width_ratios=(1.35, 1))
    figure.subplots_adjust(left=0.215, right=0.97, bottom=0.19, top=0.78, wspace=0.16)
    figure.text(0.03, 0.955, "Errar o limiar em 20 tons muda mais o resultado que o resto do processo", fontsize=16, fontweight='bold', va='top')
    figure.text(0.03, 0.03, f"Seccionamento completo simulado, {data.shape[1]} amostras com porosidade perto de 1,8%. "
                "Erro relativo: −3% leva 1,80% a 1,75%.", fontsize=10, color=SOFT)
    left, right = axes
    for k, found in enumerate(data):
        error = 100 * (found[:, 1] / found[:, 0] - 1)
        left.scatter(error, np.full(len(error), k), s=45, color=BLUE, alpha=.35, lw=0)
        left.plot([error.mean()] * 2, [k - .3, k + .3], color=INK, lw=2)
        left.text(1.0, k, f"{error.mean():+.1f}%".replace('.', ',').replace('-', '−').replace('−0,0%', '0,0%'), va='center', fontweight='bold')
    left.set_yticks(range(len(data)), sectioning.STAGES)
    left.tick_params(axis='y', labelcolor=INK)
    left.set(ylim=(len(data) - .4, -.6), xlim=(-6, 2.2), xlabel="Erro na porosidade")
    left.set_title("Cada ponto é uma amostra; o traço é a média", loc='left', fontsize=12, color=SOFT)
    right.plot(sectioning.OFFSETS, offsets.mean(axis=0), color=BLUE, lw=2, marker='o', ms=8, mec=SURFACE, mew=1.5)
    for x, y in zip(sectioning.OFFSETS, offsets.mean(axis=0)):
        if abs(x) != 10:
            right.annotate(f"{y:+.0f}%".replace('-', '−'), (x, y), (8, -14), textcoords='offset points', fontweight='bold')
    right.set(xlim=(-33, 37), ylim=(-15, 9), xlabel="Limiar deslocado, em tons de cinza", xticks=sectioning.OFFSETS)
    right.set_title("Processo completo, com o limiar errado", loc='left', fontsize=12, color=SOFT)
    percent = FuncFormatter(lambda v, _: f"{v:.0f}%".replace('-', '−'))
    left.xaxis.set_major_formatter(percent)
    right.yaxis.set_major_formatter(percent)
    for ax, axis in ((left, 'x'), (right, 'y')):
        ax.grid(axis=axis, color=GRID, lw=0.8)
        (ax.axvline if axis == 'x' else ax.axhline)(0, color=SOFT, lw=1)
        ax.set_axisbelow(True)
        ax.spines[['top', 'right', 'left', 'bottom']].set_visible(False)
        ax.tick_params(length=0)
    return figure


def fiji(folder):
    """Os mesmos objetos nos dois programas, e o volume com passos desiguais."""
    found = np.load(folder / 'fiji.npz', allow_pickle=True)['found'].item()
    figure, axes = plt.subplots(1, 2, figsize=(13, 5.9), width_ratios=(1, 1.15))
    figure.subplots_adjust(left=0.07, right=0.97, bottom=0.21, top=0.74, wspace=0.42)
    figure.text(0.03, 0.955, "Rec3D e Fiji acham os mesmos objetos; com passos desiguais, o Rec3D erra menos", fontsize=16, fontweight='bold', va='top')
    left, right = axes
    left.plot([10, 1e7], [10, 1e7], color=SOFT, lw=1)
    sets = (('nist', AQUA, "NIST, simulado"), ('seccionamento', YELLOW, "Seccionamento, simulado"),
            ('real', '#6a4ce2', "Metalografia, real"))
    sets = [s for s in sets if s[0] in found]
    total = 0
    for name, color, _ in sets:
        ours, theirs = (np.sort(found[name][k][:, 0]) for k in ('ours', 'theirs'))
        left.scatter(ours, theirs, s=50, color=color, edgecolor=SURFACE, lw=.8, zorder=3)
        total += len(ours)
    left.set(xscale='log', yscale='log', xlim=(10, 1e7), ylim=(10, 1e7), xlabel="Voxels no Rec3D", ylabel="Voxels no Fiji")
    left.set_title(f"Tamanho dos {total} objetos: iguais nos dois", loc='left', fontsize=12, color=SOFT)
    left.minorticks_off()
    figure.legend([Line2D([], [], color=c, marker='o', ls='', ms=8) for _, c, _ in sets], [t for *_, t in sets], loc='upper left',
                  bbox_to_anchor=(0.022, 0.885), ncol=3, frameon=False, fontsize=11, columnspacing=1.2, handletextpad=.2)
    for k, (name, make) in enumerate(SHAPES.items()):
        exact = make().volume
        for shift, key, color in ((-.17, 'volume', BLUE), (.17, 'fiji_volume', ORANGE)):
            errors = [100 * (found[n][key] / exact - 1) for n in found if n.startswith(f'forma {name} ')]
            right.scatter(errors, np.full(len(errors), k + shift), s=50, color=color, alpha=.75, edgecolor=SURFACE, lw=.8, zorder=3)
    right.set_yticks(range(len(SHAPES)), [n.capitalize() for n in SHAPES])
    right.tick_params(axis='y', labelcolor=INK)
    right.invert_yaxis()
    right.axvline(0, color=SOFT, lw=1)
    right.xaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:.0f}%".replace('-', '−')))
    right.set_xlabel("Erro no volume")
    right.set_title("Formas exatas, 30 fotos com passos desiguais", loc='left', fontsize=12, color=SOFT)
    figure.legend([Line2D([], [], color=c, marker='o', ls='', ms=8) for c in (BLUE, ORANGE)],
                 ["Rec3D: espessura de cada foto", "Fiji: passo médio"], loc='upper left', bbox_to_anchor=(0.56, 0.885), ncol=2,
                  frameon=False, fontsize=11, columnspacing=1.2, handletextpad=.2)
    for ax, axis in ((left, 'both'), (right, 'x')):
        ax.grid(axis=axis, color=GRID, lw=0.8)
        ax.set_axisbelow(True)
        ax.spines[:].set_visible(False)
        ax.tick_params(length=0)
    figure.text(0.03, 0.03, "ImageJ 1.54g (Fiji), 3D Objects Counter 2.0.1, mesmo limiar e mesmo tamanho mínimo. À direita, 6 sorteios de passos por forma, material simulado.",
                fontsize=10, color=SOFT)
    return figure


FIGURES = {'1-nist-poros': (nist_photo, 0), '2-nist-erro-por-tamanho': (nist_error, 0), '3-formas-exatas': (shapes, None),
           '4-alinhamento-inclinacao': (tilt, None), '5-moedas': (coins, None), '6-celulas': (cells, 1), '7-filtros': (treatments, None),
           '8-trincas': (cracks_3d, None), '9-trincas-abertura': (cracks_chart, None), '10-falta-de-fusao': (fusion_3d, None),
           '11-seccionamento': (sectioning_steps, None), '12-seccionamento-erro': (sectioning_error, 0), '13-fiji': (fiji, 0)}

if __name__ == '__main__':
    folders, out = [Path(p) for p in sys.argv[1:3]], Path(sys.argv[3])
    out.mkdir(parents=True, exist_ok=True)
    for name in sys.argv[4:] or FIGURES:
        draw, which = FIGURES[name]
        draw(folders[which] if which is not None else None).savefig(out / f'{name}.png')
        print('feita', name, flush=True)
