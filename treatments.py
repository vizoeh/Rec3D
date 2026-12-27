"""
Tratamento das fotos como uma lista de etapas, sem usar a interface.

As fotos sem tratamento ficam guardadas à parte. O que aparece na tela é sempre o resultado de
aplicar a elas as etapas ligadas, na ordem da lista: desligar ou ajustar uma refaz o resultado, sem
sobra da versão anterior. Cada etapa é um dicionário que pode virar JSON:

    kind     chave de KINDS
    params   {nome: valor}
    on       False quando desligada
    photo    nome da única foto em que ela vale, ou None para todas
    off      nomes das fotos em que uma etapa de todas foi desligada
"""
import json
import math
from collections import namedtuple
from pathlib import Path

import cv2
import numpy as np

import photos
from alignment import find_label
from i18n import mark, tr
from image_processing import get_color_stats, inside, transfer_color_stats
from photos import for_each, list_photos, stack_bits, to_uint8

# Um ajuste da etapa. options: [(valor, texto)] para uma escolha; PHOTO, para uma foto; None, um número
Param = namedtuple('Param', 'key label default low high step suffix tip options', defaults=(1, '', '', None))
PHOTO = 'photo'
DARK, LIGHT, BOTH = 'dark', 'light', 'both'
TONES = [(DARK, mark("Escuros")), (LIGHT, mark("Claros")), (BOTH, mark("Escuros e claros"))]
MIN_CONTRAST = Param('contrast', mark("Contraste mínimo"), 20, 3, 150, tip=mark(
    "Diferença de tom para o que está em volta. Um valor maior mexe em menos lugares."))

Kind = namedtuple('Kind', 'name tip error params')


# Filtros: recebem a foto em 8 bits, com 1 ou 3 canais, e devolvem outra

def on_lightness(img, operation):
    """Aplica operation(cinza) só à luminosidade, para uma foto colorida manter as cores."""
    if img.ndim == 2:
        return operation(img)
    lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)
    lab[:, :, 0] = operation(lab[:, :, 0].copy())
    return cv2.cvtColor(lab, cv2.COLOR_LAB2BGR)


def _terms(width, height, degree):
    """Os termos x^i y^j, até o grau dado, em cada px de uma foto. x e y vão de -1 a 1."""
    y, x = np.meshgrid(np.linspace(-1, 1, height), np.linspace(-1, 1, width), indexing='ij')
    return np.stack([x ** i * y ** j for i in range(degree + 1) for j in range(degree + 1 - i)], axis=-1)


def find_illumination(gray, degree=2):
    """
    A luz de fundo da foto, com 1 onde ela é a média, em uma cópia pequena. None se não dá para estimar.

    É uma superfície suave ajustada aos tons mais comuns de cada região. Poros, riscos, a etiqueta e a
    resina em volta da amostra ficam longe dela e saem da conta: não são confundidos com sombra.
    """
    factor = min(1, 256 / max(gray.shape))
    small = cv2.resize(gray, None, fx=factor, fy=factor, interpolation=cv2.INTER_AREA).astype(float)
    height, width = small.shape
    terms = _terms(width, height, degree).reshape(height * width, -1)
    values = small.ravel()
    valid = (values > 0) & (values < 250)
    if valid.sum() < 20 * terms.shape[1]:
        return None
    keep = valid & (values > 0.5 * np.median(values[valid]))
    for _ in range(12):
        fit = np.linalg.lstsq(terms[keep], values[keep], rcond=None)[0]
        distance = values - terms @ fit
        spread = 1.48 * np.median(np.abs(distance[keep] - np.median(distance[keep])))
        before, keep = keep, valid & (np.abs(distance) < 2.5 * max(spread, 1))
        if keep.sum() < 20 * terms.shape[1]:
            return None
        if np.array_equal(before, keep):
            break
    surface = (terms @ fit).reshape(height, width)
    middle = surface.ravel()[keep].mean()
    # Fora da região ajustada, a superfície pode ir longe demais
    return np.clip(surface / middle, 0.3, 3).astype(np.float32)


def fix_illumination(img, degree=2):
    """Divide a foto pela luz de fundo: um px preto continua preto, e o tom médio se mantém."""
    def fix(gray):
        light = find_illumination(gray, degree)
        if light is None:
            return gray
        light = cv2.resize(light, gray.shape[::-1], interpolation=cv2.INTER_LINEAR)
        return cv2.divide(gray, light, dtype=cv2.CV_8U)
    return on_lightness(img, fix)


def change_levels(img, contrast=100, brightness=0):
    """contrast: em %, em torno do tom médio 128. brightness: tons somados a todos os px."""
    table = (np.arange(256) - 128) * contrast / 100 + 128 + brightness
    return on_lightness(img, lambda gray: cv2.LUT(gray, np.clip(np.round(table), 0, 255).astype(np.uint8)))


def change_local_contrast(img, limit=2.0, tiles=8):
    return on_lightness(img, cv2.createCLAHE(clipLimit=limit, tileGridSize=(tiles, tiles)).apply)


def _line(length, angle):
    """Segmento de 1 px de largura, com o centro no meio do elemento."""
    half = length // 2
    x, y = round(half * math.cos(angle)), round(half * math.sin(angle))
    kernel = np.zeros((2 * abs(y) + 1, 2 * abs(x) + 1), np.uint8)
    middle = abs(x), abs(y)
    cv2.line(kernel, (middle[0] - x, middle[1] - y), (middle[0] + x, middle[1] + y), 1)
    return kernel


def outside_label(gray):
    """False na etiqueta da barra de escala: a barra é uma reta fina, e o texto, vários pontos soltos."""
    outside, label = np.ones(gray.shape, bool), find_label(gray)
    if label:
        x, y, w, h = label
        outside[y:y + h, x:x + w] = False
    return outside


def find_scratches(gray, width, length, contrast, tone=DARK):
    """
    Máscara dos riscos: o que é mais fino que width e contém uma reta de pelo menos length px. Um poro
    largo ou curto não é marcado; uma trinca fina e reta é igual a um risco e seria.
    """
    if tone == BOTH:
        return find_scratches(gray, width, length, contrast, DARK) | find_scratches(gray, width, length, contrast, LIGHT)
    if tone == LIGHT:
        gray = cv2.bitwise_not(gray)
    size = 2 * (width // 2 + 1) + 1
    smooth = cv2.GaussianBlur(gray, (3, 3), 0)
    thin = cv2.morphologyEx(smooth, cv2.MORPH_BLACKHAT, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size)))
    # Uma folga de 1 px em volta tolera o ruído e a reta entre dois ângulos testados
    near = cv2.dilate((thin >= contrast).astype(np.uint8), np.ones((3, 3), np.uint8))
    found = np.zeros_like(near)
    count = min(max(24, round(math.pi * length / 4)), 90)
    for k in range(count):
        cv2.bitwise_or(found, cv2.morphologyEx(near, cv2.MORPH_OPEN, _line(length, math.pi * k / count)), found)
    return found.astype(bool)


def remove_scratches(img, width=5, length=60, contrast=20, tone=DARK):
    """Troca cada risco pelo tom médio do que está logo ao lado dele."""
    def remove(gray):
        scratch = find_scratches(gray, width, length, contrast, tone) & outside_label(gray)
        if not scratch.any():
            return gray
        weight = np.where(scratch, 0, 1).astype(np.float32)
        total = cv2.GaussianBlur(gray * weight, (0, 0), width)
        weight = cv2.GaussianBlur(weight, (0, 0), width)
        result = gray.copy()
        around = scratch & (weight > 1e-3)
        result[around] = np.round(total[around] / weight[around]).astype(np.uint8)
        return result
    return on_lightness(img, remove)


LEVELS = 4      # Tons por passo da procura de pontos


def _fill_dark_specks(gray, area, contrast):
    # O tom em que cada px passa a fazer parte de algo com pelo menos `area` px (fechamento por área)
    level = np.full(gray.shape, 255, np.uint8)
    missing = np.ones(gray.shape, bool)
    for tone in range(int(gray.min()) // LEVELS * LEVELS + LEVELS - 1, 256, LEVELS):
        _, labels, stats, _ = cv2.connectedComponentsWithStats((gray <= tone).astype(np.uint8))
        big = stats[:, cv2.CC_STAT_AREA] >= area
        big[0] = False
        now = big[labels] & missing
        level[now] = tone
        missing &= ~now
        if not missing.any():
            break
    depth = cv2.subtract(level, gray)
    # O ponto inteiro sai, com a borda dele, se em algum px o contraste é suficiente
    _, labels = cv2.connectedComponents((depth >= LEVELS).astype(np.uint8))
    chosen = np.zeros(labels.max() + 1, bool)
    chosen[labels[depth >= contrast]] = True
    chosen[0] = False
    speck = chosen[labels]
    result = gray.copy()
    result[speck] = level[speck]
    return result


def remove_specks(img, area=20, contrast=20, tone=DARK):
    """Apaga o que é menor que area px e se destaca do que está em volta. O resto da foto não muda."""
    def remove(gray):
        result = gray
        if tone in (DARK, BOTH):
            result = _fill_dark_specks(result, area, contrast)
        if tone in (LIGHT, BOTH):
            result = cv2.bitwise_not(_fill_dark_specks(cv2.bitwise_not(result), area, contrast))
        return np.where(outside_label(gray), result, gray)
    return on_lightness(img, remove)


def invert(img, bits=8):
    # Em 12 bits, o branco é 4095, e não o maior valor do arquivo de 16
    return cv2.bitwise_not(img) if img.dtype == np.uint8 else cv2.subtract(np.full_like(img, 2 ** bits - 1), img)


KINDS = {
    'light': Kind(mark("Corrigir iluminação"), mark("Tira sombras suaves e cantos escuros da foto inteira."),
                  mark("Falha ao corrigir a iluminação"), (
        Param('degree', mark("Forma da sombra"), 2, 0, 0, options=[
            (1, mark("Reta, de um lado para o outro")), (2, mark("Suave")), (4, mark("Irregular"))],
            tip=mark("Use a mais simples que resolver. A irregular pode clarear uma região escura de verdade.")),)),
    'levels': Kind(mark("Brilho e contraste"), mark("O mesmo ajuste de tom em todos os px."),
                   mark("Falha ao mudar o contraste"), (
        Param('contrast', mark("Contraste"), 130, 10, 400, 5, "%"),
        Param('brightness', mark("Brilho"), 0, -128, 128))),
    'local': Kind(mark("Contraste local"), mark("Realça detalhes em cada região. Muda os tons de forma diferente em cada "
                                                "lugar: confira o limiar depois."),
                  mark("Falha ao mudar o contraste local"), (
        Param('limit', mark("Intensidade"), 2, 1, 10, tip=mark("Um valor alto também realça o ruído.")),
        Param('tiles', mark("Regiões por lado"), 8, 2, 32))),
    'equalize': Kind(mark("Equalizar"), mark("Deixa o brilho e o contraste das fotos parecidos com os de uma delas."),
                     mark("Falha ao equalizar"), (
        Param('reference', mark("Foto de referência"), None, 0, 0, options=PHOTO),)),
    'blur': Kind(mark("Desfoque"), mark("Filtro de mediana, que remove ruído e mantém as bordas."),
                 mark("Falha ao aplicar o desfoque"), (
        Param('size', mark("Tamanho"), 3, 3, 11, 2, " px"),)),
    'scratches': Kind(mark("Remover riscos"), mark("Apaga riscos de polimento, finos e retos. Uma trinca fina e reta também "
                                                   "seria apagada: confira a prévia."),
                      mark("Falha ao remover os riscos"), (
        Param('tone', mark("Riscos"), DARK, 0, 0, options=TONES),
        Param('width', mark("Largura máxima"), 5, 1, 40, 1, " px"),
        Param('length', mark("Comprimento mínimo"), 60, 10, 1000, 10, " px"),
        MIN_CONTRAST)),
    'specks': Kind(mark("Limpar pontos soltos"), mark("Apaga pontos menores que uma área, como poeira. Poros desse tamanho "
                                                      "também somem."),
                   mark("Falha ao limpar os pontos"), (
        Param('tone', mark("Pontos"), DARK, 0, 0, options=TONES),
        Param('area', mark("Menores que"), 20, 2, 5000, 5, " px²"),
        MIN_CONTRAST)),
    'invert': Kind(mark("Inverter cores"), mark("Troca o claro pelo escuro."), mark("Falha ao inverter as cores"), ()),
}

FILTERS = {'light': fix_illumination, 'levels': change_levels, 'local': change_local_contrast,
           'scratches': remove_scratches, 'specks': remove_specks}


# Lista de etapas

def new_step(kind, photo=None, **params):
    """Etapa ligada, com o que não foi dado no valor inicial."""
    return {'kind': kind, 'params': {p.key: params.get(p.key, p.default) for p in KINDS[kind].params},
            'on': True, 'photo': photo, 'off': []}


def value_text(param, value):
    if param.options == PHOTO:
        return Path(value).stem
    if param.options:
        return tr(dict(param.options)[value])
    return f"{value}{param.suffix}"


def describe(step):
    """'Desfoque: 5 px', no idioma atual."""
    kind = KINDS[step['kind']]
    values = ", ".join(value_text(p, step['params'][p.key]) for p in kind.params)
    return f"{tr(kind.name)}: {values}" if values else tr(kind.name)


def applies(step, name):
    """A etapa muda a foto?"""
    return bool(step['on']) and (step['photo'] == name if step['photo'] else name not in step['off'])


def different_photos(steps, names):
    """As fotos cujo tratamento não é o das outras: o que se mede nelas pode não ser comparável."""
    return [n for n in names if any(s['on'] and (s['photo'] == n or s['photo'] is None and n in s['off'])
                                    for s in steps)]


def scaled(steps, factor):
    """As etapas para fotos reduzidas: um filtro de 9 px vale 5 px na metade do tamanho."""
    powers = {('blur', 'size'): 1, ('scratches', 'width'): 1, ('scratches', 'length'): 1, ('specks', 'area'): 2}
    result = []
    for step in steps:
        params = dict(step['params'])
        for p in KINDS[step['kind']].params:
            power = powers.get((step['kind'], p.key))
            if power:
                value = round(params[p.key] * factor ** power)
                if step['kind'] == 'blur':
                    value += 1 - value % 2      # A mediana só existe para lados ímpares
                params[p.key] = min(max(value, p.low), p.high)
        result.append({**step, 'params': params})
    return result


# Do que cada foto precisa

def needs_8_bits(steps):
    """Quase todos os filtros são feitos em 8 bits. Inverter e a mediana até 5 px, não."""
    return any(s['on'] and s['kind'] != 'invert' and not (s['kind'] == 'blur' and s['params']['size'] <= 5)
               for s in steps)


class Recipe:
    """
    O que fazer com cada foto da pasta base, a partir da lista de etapas.

    box: recorte (x, y, largura, altura) ou None. Só o que está nele conta na equalização.
    edges: {foto: [polígonos]} com a área que ela ocupa depois de alinhada. Fora dela não há
        foto, e o preto precisa continuar preto.
    """

    def __init__(self, steps, base, box=None, edges=None):
        self.steps, self.base, self.box, self.edges = steps, Path(base), box, edges or {}
        files = list_photos(base) if self.base.exists() else []
        self.names = [f.name for f in files]
        deep = any(photos.info(f)[1] != np.uint8 for f in files)
        self.bits = stack_bits(files) if deep else 8
        self.convert = deep and needs_8_bits(steps)
        self._statistics = {}

    def plan(self, name, stop=None):
        """
        Lista do que é feito na foto, com tudo o que muda o resultado: dois planos iguais dão a mesma foto.
        stop: posição, na lista, da primeira etapa que não entra.
        """
        plan = [{'kind': 'to8', 'bits': self.bits}] if self.convert else []
        for i, step in enumerate(self.steps[:stop]):
            if not applies(step, name):
                continue
            params = step['params']
            if step['kind'] == 'equalize':
                if name == params['reference']:
                    continue
                params = {'reference': params['reference'], 'box': self.box and list(self.box)}
                if params['reference'] in self.names:
                    params['before'] = self.plan(params['reference'], i)
                elif 'statistics' in step['params']:
                    params['statistics'] = step['params']['statistics']
                else:
                    continue
            elif step['kind'] == 'invert':
                params = {'bits': 8 if self.convert else self.bits}
            plan.append({'kind': step['kind'], **params})
        if stop is None and plan and self.edges.get(name):
            plan.append({'kind': 'edges', 'polygons': self.edges[name]})
        return plan

    def statistics(self, item):
        """{canais: (média, desvio)} da foto de referência, no ponto da lista em que ela é usada."""
        if 'statistics' in item:
            return {int(k): tuple(map(np.array, v)) for k, v in item['statistics'].items()}
        key = json.dumps(item)
        if key not in self._statistics:
            img = to_uint8(self.run(item['reference'], item['before']), self.bits)
            img = inside(img, item['box'])
            color, gray = ((img, cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)) if img.ndim == 3
                           else (cv2.cvtColor(img, cv2.COLOR_GRAY2BGR), img))
            self._statistics[key] = {3: get_color_stats(color), 2: get_color_stats(gray)}
        return self._statistics[key]

    def apply(self, img, item):
        kind, params = item['kind'], {k: v for k, v in item.items() if k != 'kind'}
        if kind == 'to8':
            return to_uint8(img, params['bits'])
        if kind == 'edges':
            return keep_inside(img, params['polygons'])
        if kind == 'invert':
            return invert(img, params['bits'])
        if kind == 'blur':
            return cv2.medianBlur(img, params['size'])
        if kind == 'equalize':
            return transfer_color_stats(self.statistics(item)[img.ndim], img, params['box'])
        return FILTERS[kind](img, **params)

    def run(self, name, plan, start=None):
        """A foto com o plano aplicado. start: (imagem, itens já feitos nela), para não começar da base."""
        img, done = start or (photos.read(self.base / name), 0)
        for item in plan[done:]:
            img = self.apply(img, item)
        return img


def keep_inside(img, polygons):
    """Deixa preto o que está fora de algum dos polígonos."""
    mask = np.full(img.shape[:2], 255, np.uint8)
    for polygon in polygons:
        part = np.zeros_like(mask)
        cv2.fillConvexPoly(part, np.round(np.array(polygon) * 256).astype(np.int32), 255, shift=8)
        mask &= part
    return cv2.bitwise_and(img, img, mask=mask)


def freeze_reference(steps, name, recipe):
    """
    As etapas para quando a foto name sair do projeto: a equalização que a usava como referência guarda a
    média e o desvio dela, e o resultado das outras não muda.
    """
    result = []
    for i, step in enumerate(steps):
        if step['kind'] == 'equalize' and step['params']['reference'] == name and name in recipe.names:
            item = {'reference': name, 'box': recipe.box and list(recipe.box), 'before': recipe.plan(name, i)}
            values = {str(k): [v.tolist() for v in pair] for k, pair in recipe.statistics(item).items()}
            step = {**step, 'params': {**step['params'], 'statistics': values}}
        result.append(step)
    return result


def apply_recipe(recipe, target, before=None, progress=None):
    """
    Grava em target o resultado de cada foto. Devolve os nomes das que mudaram.

    before: a Recipe que gerou o que está em target, ou None para refazer tudo. Com ela, uma foto que não
    muda não é tocada, e uma etapa acrescentada no fim parte do resultado atual.
    """
    target = Path(target)
    # As referências antes, uma vez só: várias fotos esperariam a mesma conta
    plans = {name: recipe.plan(name) for name in recipe.names}
    for plan in plans.values():
        for item in plan:
            if item['kind'] == 'equalize':
                recipe.statistics(item)

    def process(name):
        new, start = plans[name], None
        if before is not None:
            old = before.plan(name)
            if old == new:
                return None
            if old and new[:len(old)] == old:
                start = photos.read(target / name), len(old)
        photos.write(target / name, recipe.run(name, new, start))
        return name

    return [name for name in for_each(recipe.names, process, progress) if name]
