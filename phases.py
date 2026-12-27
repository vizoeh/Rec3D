"""
Fases do material: o que se mede, por faixa de tom de cinza, e a medição de cada uma.

Uma fase é um dict guardado no projeto. Aqui não há janela: a janela Medir objetos e o relatório usam
as mesmas funções.
"""
import copy
from dataclasses import dataclass, field

import numpy as np

from i18n import mark, tr
from pores import Settings, analyse
from scale import METERS

DARK, BRIGHT, BAND = 'dark', 'bright', 'band'
KINDS = {       # Nomes sugeridos
    'pores': mark("Poros"), 'particles': mark("Partículas"), 'inclusions': mark("Inclusões"), 'fibers': mark("Fibras"),
    'grains': mark("Grãos"), 'cells': mark("Células"), 'matrix': mark("Matriz"), 'objects': mark("Objetos"),
}
RANGES = {DARK: mark("Mais escuro que o limiar"), BRIGHT: mark("Mais claro que o limiar"), BAND: mark("Entre dois tons")}
DEFAULTS = {'skip_marks': True, 'skip_outside': True, 'regions': [], 'phases': []}
NECK = 70       # Separa onde o pescoço é mais estreito que isto, em % do objeto menor


def new_phase(kind='pores', select=DARK, low=0, high=255, **values):
    """name: vazio usa o nome do tipo, no idioma da tela. ignored: [foto, x, y] em px da foto original."""
    return {'kind': kind, 'name': '', 'select': select, 'low': low, 'high': high, 'min_voxels': 20,
            'split': False, 'neck': NECK, 'ignored': [], **values}


def load_state(state=None):
    """O que veio do projeto, completo. Antes das fases, havia uma só, clara ou escura."""
    state = copy.deepcopy(state or {})
    result = {**copy.deepcopy(DEFAULTS), **{key: state[key] for key in DEFAULTS if key in state}}
    if not result['phases']:
        bright = state.get('bright', False)
        result['phases'] = [new_phase('particles' if bright else 'pores', BRIGHT if bright else DARK,
                                      min_voxels=state.get('min_voxels', 20), ignored=state.get('ignored', []))]
    return result


def phase_title(phase):
    return phase['name'] or tr(KINDS[phase['kind']])


def fraction_title(phase):
    return tr("Porosidade") if phase['kind'] == 'pores' and not phase['name'] else tr("Fração em volume")


def tone_text(phase, threshold):
    """A faixa de tons, para tabelas. threshold: o limiar geral."""
    if phase['select'] == BAND:
        return tr("{low} a {high}", low=phase['low'], high=phase['high'])
    return tr("menor que {tone}", tone=threshold) if phase['select'] == DARK else tr("{tone} ou maior", tone=threshold)


def free_band(phases, threshold):
    """Maior faixa de tons que nenhuma fase usa, para começar uma nova."""
    used = np.zeros(256, bool)
    for phase in phases:
        used |= phase_settings(phase, threshold).pick(np.arange(256), threshold)
    best, start = (0, 255), None
    longest = 0
    for tone in range(257):
        if tone < 256 and not used[tone]:
            start = tone if start is None else start
        elif start is not None:
            if tone - start > longest:
                longest, best = tone - start, (start, tone - 1)
            start = None
    return best


def phase_settings(phase, threshold, **values):
    return Settings(threshold=threshold, bright=phase['select'] == BRIGHT,
                    band=(phase['low'], phase['high']) if phase['select'] == BAND else None,
                    min_voxels=phase['min_voxels'], split=phase['neck'] / 100 if phase['split'] else 0, **values)


def settings_of(volume, images, state, phase):
    """volume: o VolumeWidget, de onde vem o limiar. images: a ImagesArea."""
    return phase_settings(
        phase, volume.threshold_spin.value(), own=volume.own_layers(), regions=regions(images, state),
        skip_marks=state['skip_marks'], skip_outside=state['skip_outside'],
        dark=any(p['select'] == DARK for p in state['phases']))


# Posições guardadas em px da foto original, como as medidas da área Imagens: assim continuam no lugar
# depois de recortar, alinhar ou reduzir.

def matrix(images, index=0):
    """Leva a foto original à atual."""
    return images.frame(images.names()[index])


def regions(images, state):
    """Regiões excluídas em px das fotos atuais."""
    boxes = []
    for x0, y0, x1, y1 in state['regions']:
        corners = matrix(images) @ np.array([(x, y, 1) for x in (x0, x1) for y in (y0, y1)], float).T
        (left, right), (top, bottom) = ((c.min(), c.max()) for c in corners[:2] / corners[2])
        boxes.append((round(left), round(top), round(right), round(bottom)))
    return boxes


@dataclass
class Result:
    """Uma fase medida. ignored: os números, na tabela, dos objetos que não contam."""
    analysis: object
    unit: str
    ignored: set = field(default_factory=set)
    colors: object = None       # Cor de cada objeto na foto, calculada quando ela aparece

    def __post_init__(self):
        self.summary = self.analysis.summary(self.ignored)

    def ignore(self, numbers):
        self.ignored = set(numbers)
        self.summary = self.analysis.summary(self.ignored)

    def number_at(self, i, x, y):
        """Número do objeto naquele px da área analisada, ou 0."""
        h, w = self.analysis.shape
        if not (0 <= x < w and 0 <= y < h):
            return 0
        position = np.searchsorted(self.analysis.index[i], y * w + x)
        index = self.analysis.index[i]
        return int(self.analysis.label[i][position]) if position < len(index) and index[position] == y * w + x else 0


MISSING = {'pixel': mark("o tamanho do pixel"), 'heights': mark("as alturas das fotos"), 'unit': mark("a unidade das alturas")}


def missing(volume, images):
    """O que falta para medir: 'gray', 'pixel', 'heights' (valores) e 'unit' (unidade delas)."""
    found = set() if volume.manager.is_grayscale else {'gray'}
    if volume.real_geometry() is None:
        scale = volume.scale_manager
        if scale.unit_x not in METERS or scale.unit_y not in METERS:
            found.add('pixel')
        if not images.unitCombo.currentData():
            found.add('unit')
        if not images.height_step()[1] and ('unit' not in found or all(v is None for v in images.height_values())):
            found.add('heights')
    return found


def measure(volume, images, state, phase, progress=None):
    """
    Mede uma fase dentro dos cortes da área Volume. É preciso ter volume.real_geometry().
    progress: função(feito, total) que devolve False para cancelar (PoresCancelled).
    """
    dx, dy, thickness, unit = volume.real_geometry()
    height = float(np.sum(thickness))
    low, high = volume.cut_ranges['z']
    _, rows, columns = volume.get_cut_box()
    box = ((low / 100 * height, max(high, low + 0.01) / 100 * height), rows, columns)
    result = Result(analyse(volume.manager.volume, thickness, (dx, dy), settings_of(volume, images, state, phase), box,
                            progress), unit)
    if phase['ignored']:
        result.ignore(find_ignored(images, phase, result))
    return result


def find_ignored(images, phase, result):
    """Objetos que hoje ocupam os pontos que o usuário mandou ignorar."""
    names, found = images.names(), set()
    _, (y0, _), (x0, _) = result.analysis.box
    layers = result.analysis.layers.tolist()
    for name, x, y in phase['ignored']:
        if name in names and names.index(name) in layers:
            index = names.index(name)
            px, py, scale = matrix(images, index) @ (x, y, 1)
            number = result.number_at(layers.index(index), int(px / scale) - x0, int(py / scale) - y0)
            if number:
                found.add(number)
    return found


def anchor(images, analysis, number):
    """[foto, x, y] de um px do objeto, em px da foto original."""
    i = int(analysis.pores['first'][number - 1])
    inside = analysis.index[i][analysis.label[i] == number]
    y, x = divmod(int(inside[len(inside) // 2]), analysis.shape[1])
    _, (y0, _), (x0, _) = analysis.box
    layer = int(analysis.layers[i])
    px, py, scale = np.linalg.inv(matrix(images, layer)) @ (x + x0 + 0.5, y + y0 + 0.5, 1)
    return [images.names()[layer], float(px / scale), float(py / scale)]


def tones_shared(results):
    """(sem fase, em mais de uma): partes do volume analisado, pelos tons das fases medidas."""
    analysis = results[0].analysis
    count = sum(r.analysis.settings.pick(np.arange(256), r.analysis.thresholds()[:, None]).astype(int) for r in results)
    weight = analysis.histogram * analysis.thickness[:, None]
    total = weight.sum()
    if not total:
        return 0.0, 0.0
    return float(weight[np.broadcast_to(count == 0, weight.shape)].sum() / total), float(
        weight[np.broadcast_to(count > 1, weight.shape)].sum() / total)
