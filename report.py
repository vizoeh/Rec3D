"""
O relatório: os blocos escolhidos pelo usuário e o conteúdo deles, sem janela.

state (guardado no projeto) diz o que mostrar, nunca os números: build() lê os números do projeto a cada vez,
e assim eles acompanham o que mudou. A exceção são as vistas 3D, que são imagens; ver view_facts.

O conteúdo é uma lista de Heading, Paragraph, Table e Picture. report_writers.py o leva às páginas da tela,
ao PDF e ao Word.
"""
import copy
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import numpy as np
from PySide6.QtGui import QImage

import help_window
import phases
import photos
import report_charts
import treatments
from formatting import number, significant
from functions import NEW, OWN, PHOTO, Value
from i18n import decimal, mark, tr
from pores import SHAPE_SLICES, WHOLE_SLICES, connection, reliability
from pores_window import LEVEL_NAMES, PORE, SEPARATED, neighbour_colors, pore_columns, short, situation
from qt_images import to_qimage
from scale import METERS

DPI = 300
MARGIN = 20             # Milímetros em volta da página
PAPERS = {'A4': (210, 297), 'Letter': (215.9, 279.4)}
SMALL = 0.85            # Letra das notas, dos gráficos e das tabelas, em relação à do texto

TEXT, SAMPLE, MEASURES, RESULTS, SUMMARY, OBJECTS, CHART, PHOTO_BLOCK, VIEW, PARAMETERS = KIND_KEYS = (
    'text', 'sample', 'measures', 'results', 'summary', 'objects', 'chart', 'photo', 'view', 'parameters')
KINDS = dict(zip(KIND_KEYS, (
    mark("Texto"), mark("Amostra"), mark("Medidas por foto"), mark("Resultados e valores"), mark("Resumo dos objetos"),
    mark("Lista de objetos"), mark("Gráfico"), mark("Foto"), mark("Vista 3D"), mark("Como os números foram obtidos"))))
SIZES, LAYERS, COLUMN = 'sizes', 'layers', 'column'
CHARTS = {SIZES: mark("Objetos por tamanho"), LAYERS: mark("Fração ao longo da profundidade"), COLUMN: mark("Um valor por foto")}
ALL_PHASES = -1
NEEDS_PHASES = {SUMMARY, OBJECTS}

DEFAULTS = {
    TEXT: {'text': ''}, SAMPLE: {}, MEASURES: {'stats': True}, RESULTS: {}, SUMMARY: {'phase': ALL_PHASES},
    OBJECTS: {'phase': 0, 'count': 10}, CHART: {'chart': SIZES, 'phase': 0, 'column': 'height', 'width': 80},
    PHOTO_BLOCK: {'photo': '', 'bar': True, 'phase': None, 'width': 60},
    VIEW: {'picture': None, 'look': None, 'facts': None, 'width': 70}, PARAMETERS: {},
}


# Conteúdo

@dataclass
class Heading:
    text: str
    level: int = 1      # 0: o título do relatório


@dataclass
class Paragraph:
    text: str
    kind: str = 'text'  # 'text', 'note' (letra menor) ou 'warning'


@dataclass
class Table:
    header: list
    rows: list          # Textos prontos
    numeric: list       # Por coluna: alinhada à direita?
    footer: int = 0     # Quantas das últimas linhas são de resumo (média, desvio)


@dataclass
class Picture:
    image: QImage
    width: float        # Parte da largura do texto, de 0 a 1
    caption: str = ""


# Estado

def new_block(kind, /, **values):
    """items: {chave: {'on', 'digits', 'unit'}}, só do que o usuário mudou. digits None: casas automáticas."""
    return {'kind': kind, 'title': '', 'break': False, 'items': {}, **copy.deepcopy(DEFAULTS[kind]), **values}


def load_state(state=None):
    """O que veio do projeto, completo. Sem nada, o relatório inicial."""
    state = copy.deepcopy(state or {})
    page = {'paper': 'A4', 'landscape': False, 'font': 'Arial', 'size': 10, **state.get('page', {})}
    blocks = state.get('blocks')
    if blocks is None:
        blocks = [new_block(SAMPLE), new_block(SUMMARY), new_block(CHART), new_block(PARAMETERS)]
    return {'title': state.get('title', ''), 'author': state.get('author', ''), 'page': page,
            'blocks': [new_block(b['kind'], **b) for b in blocks if b.get('kind') in KINDS]}


def template(state):
    """O mesmo relatório para outra amostra: sem o título, os textos nem as vistas e fotos, que são desta."""
    blocks = [{**b, 'text': ''} if b['kind'] == TEXT else {**b, 'photo': ''} if b['kind'] == PHOTO_BLOCK else b
              for b in state['blocks'] if b['kind'] != VIEW]
    return copy.deepcopy({**state, 'title': '', 'blocks': blocks})


def block_title(block):
    return block['title'] or tr(KINDS[block['kind']])


def needed_phases(state, count):
    """As fases que precisam estar medidas."""
    found = set()
    for block in state['blocks']:
        uses = block['kind'] in NEEDS_PHASES or block['kind'] == CHART and block['chart'] != COLUMN \
            or block['kind'] == PHOTO_BLOCK and block['phase'] is not None
        if uses:
            found |= set(range(count)) if block['phase'] == ALL_PHASES else {block['phase']} & set(range(count))
    return sorted(found)


def page_pixels(page):
    """(largura, altura) da página em px de impressão."""
    size = [side / 25.4 * DPI for side in PAPERS[page['paper']]]
    return tuple(round(v) for v in (reversed(size) if page['landscape'] else size))


def text_width(page):
    return page_pixels(page)[0] - 2 * round(MARGIN / 25.4 * DPI)


def font_pixels(page, factor=1.0):
    return max(1, round(page['size'] * factor * DPI / 72))


# Números, casas decimais e unidades

@dataclass
class Item:
    """Uma medida que pode entrar em um bloco."""
    key: str
    title: str
    unit: str = ""
    on: bool = True
    formatted: bool = True      # É um número com casas decimais escolhíveis?


UNIT = re.compile(r'(1/)?(nm|μm|mm|cm)([²³]?)')


def unit_choices(unit):
    """Unidades em que o número pode ser escrito: μm³ também em nm³, mm³ e cm³."""
    match = UNIT.fullmatch(unit)
    return [f"{match[1] or ''}{base}{match[3]}" for base in METERS] if match else []


def converted(value, unit, wanted):
    a, b = UNIT.fullmatch(unit), UNIT.fullmatch(wanted or '')
    if not a or not b or a[1] != b[1] or a[3] != b[3]:
        return value, unit
    power = {'': 1, '²': 2, '³': 3}[a[3]] * (-1 if a[1] else 1)
    return value * (METERS[a[2]] / METERS[b[2]]) ** power, wanted


def choice(block, item):
    return {'on': item.on, 'digits': None, 'unit': None, **block['items'].get(item.key, {})}


def written(value, option, auto=significant):
    """O número com as casas escolhidas, mesmo que sejam zeros, ou com as automáticas."""
    if option['digits'] is None:
        return auto(value)
    text = f"{value:.{option['digits']}f}"
    return (text.lstrip('-') if not float(text) else text).replace('.', decimal())


def with_unit(value, unit, option, auto=significant):
    value, unit = converted(value, unit, option['unit'])
    return f"{written(value, option, auto)} {unit}".rstrip()


def titled(title, unit):
    return f"{title} ({unit})" if unit else title


# De onde vêm os números

@dataclass
class Source:
    """O projeto como ele está agora. Crie outro a cada build(): os resultados das funções são guardados aqui."""
    images: object              # A ImagesArea
    volume: object              # O VolumeWidget, já com as fotos e alturas atuais
    phases_state: dict
    results: dict = field(default_factory=dict)     # {posição da fase: phases.Result}
    pictures: dict = field(default_factory=dict)    # {id da vista: QImage}
    old_views: set = field(default_factory=set)     # As vistas feitas antes da última mudança do projeto
    name: str = ""              # Nome do projeto

    def __post_init__(self):
        self.names = self.images.names()
        self.evaluator = self.images.evaluator()
        self.table_keys = {}
        for key, title in self.images.table_columns():
            if isinstance(key, tuple):
                name = ('n:' if key[0] == NEW else 'm:') + key[1]
                title = tr("{name}, nova", name=key[1]) if key[0] == NEW else key[1]
            else:
                name = f'v:{key.name}' if isinstance(key, Value) else f'f:{key}'
            self.table_keys[name] = key, title

    def stem(self, name):
        return Path(name).stem

    # Medidas por foto

    def columns(self):
        unit = self.images.height_unit()
        found = [Item('height', tr("Altura"), unit), Item('thickness', tr("Espessura"), unit)]
        for name, (key, title) in self.table_keys.items():
            own = next((m.unit for m in self.images.measures if isinstance(key, tuple) and m.name == key[1]), None)
            if own is None:     # O resultado diz a unidade
                own = next((cell[1] for cell in self.column(name) if cell), "")
            found.append(Item(name, title, own))
        return found

    def column(self, key):
        """[(número, unidade) ou None], um por foto."""
        if key in ('height', 'thickness'):
            unit = self.images.height_unit()
            values = self.images.height_values() if key == 'height' else self.images.thicknesses_for(self.evaluator)
            return [None if v is None else (v, unit) for v in values]
        if key not in self.table_keys:
            return [None] * len(self.names)
        return [self.images.table_cell(self.evaluator, i, self.table_keys[key][0])[0] for i in range(len(self.names))]

    # Resultados do projeto e valores de uma foto só

    def project_values(self):
        """[(Item, (número, unidade) ou None, motivo ou observação)]"""
        found = []
        for function, value, error, partial in self.images.project_results():
            note = error or "; ".join(tr("{name}: {n} de {total} fotos", name=name, n=n, total=total)
                                      for name, (n, total) in partial.items())
            found.append((Item(f'f:{function.name}', function.name, value[1] if value else ""), value, note))
        for value in self.images.values:
            if value.photo in self.names:
                result, error = self.evaluator.attempt_value(value, self.names.index(value.photo))
                title = tr("{name}, na foto {photo}", name=value.name, photo=self.stem(value.photo))
                found.append((Item(f'v:{value.photo}:{value.name}', title, result[1] if result else ""), result, error or ""))
        return found

    # Amostra

    def sample_values(self):
        """[(Item, valor)]. O valor é um texto pronto ou (número, unidade)."""
        images, volume = self.images, self.volume
        found = [(Item('photos', tr("Fotos"), formatted=False), str(len(self.names)))]
        if volume.manager.volume is None:
            return found
        height, width = volume.manager.dims[1:3]
        scale, unit = volume.scale_manager, self.images.height_unit()
        found.append((Item('pixels', tr("Tamanho das fotos"), formatted=False), f"{width} × {height} px"))
        if scale.unit_x in METERS:
            found += [(Item('pixel', tr("Tamanho do pixel"), scale.unit_x), (scale.scale_x, scale.unit_x)),
                      (Item('width', tr("Largura"), scale.unit_x), (width * scale.scale_x, scale.unit_x)),
                      (Item('length', tr("Comprimento"), scale.unit_y), (height * scale.scale_y, scale.unit_y))]
        steps = [v for v in images.thicknesses_for(self.evaluator) if v is not None]
        if steps:
            found += [(Item('depth', tr("Profundidade total"), unit), (sum(steps), unit)),
                      (Item('step', tr("Espessura média das camadas"), unit), (float(np.mean(steps)), unit)),
                      (Item('thickest', tr("Camada mais grossa"), unit, on=False), (max(steps), unit))]
        real = volume.real_geometry()
        if real:
            dx, dy, thickness, own = real
            found.append((Item('volume', tr("Volume reconstruído"), f"{own}³"),
                          (width * dx * height * dy * float(np.sum(thickness)), f"{own}³")))
        return found

    # Objetos

    def phase(self, index):
        """(fase, Result ou None), ou None se a fase foi apagada."""
        listed = self.phases_state['phases']
        return (listed[index], self.results.get(index)) if index is not None and 0 <= index < len(listed) else None

    def problem(self):
        """Por que os objetos não foram medidos."""
        if self.volume.manager.volume is None:
            return tr("Abra as fotos antes de medir.")
        found = phases.missing(self.volume, self.images)
        if 'gray' in found:
            return tr("Para medir objetos, converta as fotos para escala de cinza.")
        if found:
            return tr("Para medir objetos, falta: {items}.",
                      items=", ".join(tr(text) for key, text in phases.MISSING.items() if key in found))
        return tr("Os objetos ainda não foram medidos. Clique em Atualizar.")


def summary_items(phase, unit):
    """[(Item, nível de confiança que vale para ele: 'porosity', 'volume', 'shape' ou None)]"""
    return [
        (Item('porosity', phases.fraction_title(phase), "%"), 'porosity'),
        (Item('interval', tr("Intervalo de 95 %"), "%"), 'porosity'),
        (Item('count', phases.phase_title(phase), formatted=False), None),
        (Item('density', tr("Objetos por volume"), f"1/{unit}³", on=False), None),
        (Item('mean_volume', tr("Volume médio"), f"{unit}³"), 'volume'),
        (Item('median_diameter', tr("Diâmetro mediano"), unit), 'volume'),
        (Item('largest_diameter', tr("Maior diâmetro"), unit), 'volume'),
        (Item('analysed_volume', tr("Volume analisado"), f"{unit}³"), None),
        (Item('excluded', tr("Fora da análise"), "%", on=False), None),
        (Item('noise', tr("Descartado como ruído"), "%", on=False), None),
        (Item('contacts', tr("Ligações entre objetos"), on=False, formatted=False), None),
        (Item('contact_width', tr("Largura mediana das ligações"), unit, on=False), None),
        (Item('networks', tr("Redes de objetos que se tocam"), on=False, formatted=False), None),
        (Item('largest_network', tr("Volume na maior rede"), "%", on=False), None),
    ]


def object_items(unit):
    shown = {'volume', 'diameter', 'layers', 'major', 'minor'}
    units = {'volume': f"{unit}³", 'max_area': f"{unit}²", 'tilt': "°", 'azimuth': "°",
             **dict.fromkeys(('diameter', 'major', 'middle', 'minor', 'x', 'y', 'z'), unit)}
    whole = {'layers', 'neighbours', 'network'}
    found = []
    for title, key, _ in pore_columns(unit):
        own = units.get(key, "")
        found.append(Item(key, title.removesuffix(f" ({own})") if own else title, own, key in shown, key not in whole))
    return [*found, Item('situation', tr("Situação"), formatted=False)]


def block_items(block, source):
    """[Item] que o usuário pode ligar, com casas e unidade. Vazia se o bloco não tem."""
    kind = block['kind']
    if kind == SAMPLE:
        return [item for item, _ in source.sample_values()]
    if kind == MEASURES:
        return source.columns()
    if kind == RESULTS:
        return [item for item, _, _ in source.project_values()]
    if kind == CHART and block['chart'] == COLUMN:
        return [item for item in source.columns() if item.key == block['column']]
    if kind in NEEDS_PHASES or kind == CHART and block['chart'] == SIZES:
        phase = source.phase(max(block['phase'], 0))
        unit = next((r.unit for r in source.results.values()), source.volume.scale_manager.unit_x)
        if phase and kind != CHART:
            return object_items(unit) if kind == OBJECTS else [item for item, _ in summary_items(phase[0], unit)]
    return []


# O que diz de onde veio cada número

def method_note(phase, result):
    """Os parâmetros da medição de uma fase, para ficar junto do resultado."""
    settings, count = result.analysis.settings, len(result.analysis.layers)
    parts = [tr("Tons: {tones}", tones=phases.tone_text(phase, settings.threshold)),
             tr("{n} fatias", n=count) if count != 1 else tr("1 fatia"),
             tr("menor tamanho: {n} px", n=settings.min_voxels)]
    own = 0 if settings.band else len(set(settings.own) & set(result.analysis.layers.tolist()))
    if own:
        parts.append(tr("fotos com limiar próprio: {n}", n=own))
    if settings.split:
        parts.append(tr("objetos encostados separados em pescoços de até {neck} %", neck=round(100 * settings.split)))
    if result.ignored:
        parts.append(tr("objetos ignorados: {n}", n=len(result.ignored)))
    if settings.regions:
        parts.append(tr("regiões excluídas: {n}", n=len(settings.regions)))
    return "; ".join(parts) + "."


def trust_note(result):
    """Por que a confiança é essa."""
    r = reliability(result.analysis, result.summary, result.ignored)
    if not r['count']:
        return ""
    low, high = (short(100 * v) for v in r['threshold_range'])
    text = (tr("Com a faixa 10 tons mais estreita ou mais larga em cada lado, a fração iria de {low} a {high}.",
               low=f"{low} %", high=f"{high} %") if result.analysis.settings.band else
            tr("Com o limiar 10 tons abaixo ou acima, a fração iria de {low} a {high}.", low=f"{low} %", high=f"{high} %"))
    text += " " + tr("{whole} de {count} estão inteiros e ocupam {n} fatias ou mais, com erro de até 8 %.",
                     whole=r['whole'], count=r['count'], n=WHOLE_SLICES)
    if r['cut']:
        text += " " + tr("{cut} foram cortados pela borda do volume: o volume deles é um mínimo.", cut=r['cut'])
    if r['height'] < r['width']:
        text += " " + tr("As camadas somam menos altura que a largura típica de um objeto: o número vale para esta "
                         "região, e não para a peça inteira.")
    return text


def heights_note(source):
    images = source.images
    origin = (tr("calculadas pela função {name}", name=images.height_function) if images.height_function else
              tr("digitadas"))
    return tr("Alturas: {origin}. Cada foto vai: {strategy}. Pixel: {pixel}.", origin=origin,
              strategy=images.combo_strategy.currentText().lower(), pixel=pixel_text(source))


def pixel_text(source):
    scale = source.volume.scale_manager
    if scale.unit_x not in METERS:
        return tr("não definido")
    x, y = f"{significant(scale.scale_x)} {scale.unit_x}", f"{significant(scale.scale_y)} {scale.unit_y}"
    return x if x == y else f"{x} × {y}"


def cuts_text(cuts):
    return ", ".join(tr("{axis} de {low} a {high} %", axis=axis.upper(), low=number(low, 1), high=number(high, 1))
                     for axis, (low, high) in cuts.items() if (low, high) != (0, 100))


def parameter_rows(source):
    """[(parâmetro, valor)] do projeto inteiro, na ordem em que as coisas são feitas."""
    images, volume, names = source.images, source.volume, source.names
    rows = [(tr("Programa"), f"Rec3D {help_window.VERSION}"), (tr("Fotos"), str(len(names)))]
    if images.resample != 1:
        rows.append((tr("Fotos reduzidas a"), f"{number(100 * images.resample, 1)} %"))
    if images.crop:
        x, y, w, h = images.crop
        rows.append((tr("Recorte"), tr("{w} × {h} px, a partir de ({x}, {y})", w=w, h=h, x=x, y=y)))
    known = [images.alignment[n] for n in names if n in images.alignment]
    if known:
        zoom = [info for info in known if abs(info['zoom'] - 1) > 1e-6]
        manual = sum(info['status'] == 'Ajustada à mão' for info in known)
        text = images.alignment_summary()[0] + "; " + (
            tr("ampliação corrigida em {n} fotos", n=len(zoom)) if zoom else tr("sem correção de ampliação"))
        rows.append((tr("Alinhamento"), text + ("; " + tr("ajustadas à mão: {n}", n=manual) if manual else "")))
    else:
        rows.append((tr("Alinhamento"), tr("não feito")))
    steps = [s for s in images.steps if s['on']]
    for i, step in enumerate(steps, 1):
        text = treatments.describe(step)
        if step['photo']:
            text += " (" + tr("só na foto {name}", name=source.stem(step['photo'])) + ")"
        elif step['off']:
            text += " (" + tr("menos em {names}", names=", ".join(source.stem(n) for n in step['off'])) + ")"
        rows.append((tr("Tratamento {n}", n=i), text))
    if not steps:
        rows.append((tr("Tratamentos"), tr("nenhum")))
    rows.append((tr("Tamanho do pixel"), pixel_text(source)))
    strategy = images.combo_strategy.currentText().lower()
    missing = sum(v is None for v in images.height_values())
    rows += [(tr("Unidade das alturas"), images.height_unit() or tr("não definida")),
             (tr("Alturas"), (images.height_function or tr("digitadas"))
              + ("; " + tr("faltam {n}, estimadas pelas vizinhas", n=missing) if 0 < missing < len(names) else "")),
             (tr("Espessura: cada foto vai"), strategy)]
    for function in images.functions:
        inputs = f"({'; '.join(function.arguments)})" if function.arguments else ""
        rows.append((tr("Função {name}", name=function.name + inputs), " ".join(function.text.split())))
    cuts = cuts_text(volume.cut_ranges)
    if cuts:
        rows.append((tr("Só a parte dentro dos cortes foi medida"), cuts))
    for index in sorted(source.results):
        phase, result = source.phase(index)
        rows.append((phases.phase_title(phase), method_note(phase, result)))
        own = {} if result.analysis.settings.band else result.analysis.settings.own
        own = [f"{source.stem(names[i])}: {tone}" for i, tone in sorted(own.items()) if i in result.analysis.layers]
        if own:
            rows.append((tr("Limiares próprios"), ", ".join(own)))
    return rows


# Blocos

def _measures(block, source, page):
    chosen = [(item, choice(block, item)) for item in source.columns()]
    chosen = [(item, option) for item, option in chosen if option['on']]
    if not chosen or not source.names:
        return [Paragraph(tr("Nenhuma medida escolhida."), 'warning')]
    header, columns, stats = [tr("Foto")], [], []
    for item, option in chosen:
        cells = [cell and converted(*cell, option['unit']) for cell in source.column(item.key)]
        units = {cell[1] for cell in cells if cell}
        same = len(units) == 1
        header.append(titled(item.title, min(units) if same else ""))
        columns.append(["–" if cell is None else written(cell[0], option) + ("" if same else f" {cell[1]}").rstrip()
                        for cell in cells])
        values = [cell[0] for cell in cells if cell] if same and item.key != 'height' else []
        mean, spread = np.mean(values) if values else 0, np.std(values, ddof=1) if len(values) > 1 else 0
        spread = 0.0 if spread < 1e-9 * abs(mean) else spread       # Só o arredondamento do computador
        stats.append((written(mean, option) if values else "", written(spread, option) if len(values) > 1 else ""))
    rows = [[source.stem(name), *(column[i] for column in columns)] for i, name in enumerate(source.names)]
    footer = 0
    if block['stats'] and any(mean for mean, _ in stats):
        rows += [[tr("Média"), *(mean for mean, _ in stats)], [tr("Desvio padrão"), *(std for _, std in stats)]]
        footer = 2
    found = [Table(header, rows, [False] + [True] * len(chosen), footer), Paragraph(heights_note(source), 'note')]
    empty = sum(column.count("–") for column in columns)
    if empty:
        found.append(Paragraph(tr("Campos sem valor: {n}.", n=empty), 'warning'))
    return found


def _results(block, source, page):
    rows = []
    for item, value, note in source.project_values():
        option = choice(block, item)
        if option['on']:
            rows.append([item.title, with_unit(*value, option) if value else "–", note])
    if not rows:
        return [Paragraph(tr("O projeto não tem funções com um resultado só, nem valores de uma foto."), 'warning')]
    if not any(row[2] for row in rows):
        return [Table([tr("Nome"), tr("Resultado")], [row[:2] for row in rows], [False, True])]
    return [Table([tr("Nome"), tr("Resultado"), tr("Observação")], rows, [False, True, False])]


def _sample(block, source, page):
    rows = []
    for item, value in source.sample_values():
        option = choice(block, item)
        if option['on']:
            rows.append([item.title, value if isinstance(value, str) else with_unit(*value, option)])
    return [Table([tr("Característica"), tr("Valor")], rows, [False, False])] if rows else []


def _measured_phases(block, source):
    """([(fase, Result)], avisos)"""
    indices = range(len(source.phases_state['phases'])) if block['phase'] == ALL_PHASES else [block['phase']]
    found = [source.phase(i) for i in indices]
    if None in found:
        return [], [Paragraph(tr("A fase deste bloco foi apagada. Escolha outra."), 'warning')]
    ready = [(phase, result) for phase, result in found if result]
    return ready, [] if len(ready) == len(found) else [Paragraph(source.problem(), 'warning')]


def _summary(block, source, page):
    ready, content = _measured_phases(block, source)
    for phase, result in ready:
        summary, analysis = result.summary, result.analysis
        r, c = reliability(analysis, summary, result.ignored), connection(analysis, result.ignored)
        values = {**summary, 'contacts': c['contacts'] if analysis.settings.split else None, 'contact_width': c['width'],
                  'networks': c['networks'], 'largest_network': c['largest']}
        if not analysis.settings.split or not c['contacts']:
            values['contact_width'] = None
        rows = []
        for item, level in summary_items(phase, result.unit):
            option, value = choice(block, item), values[item.key]
            if not option['on']:
                continue
            if value is None:
                text = "–"
            elif item.key == 'interval':
                text = tr("{low} a {high}", low=written(100 * value[0], option, short), high=written(100 * value[1], option, short)) + " %"
            elif item.unit == "%":
                text = f"{written(100 * value, option, short)} %"
            else:
                text = with_unit(value, item.unit, option, short) if item.formatted else str(value)
            rows.append([item.title, text, tr(LEVEL_NAMES[r[level]]) if level and r['count'] else ""])
        if len(ready) > 1:
            content.append(Heading(phases.phase_title(phase), 2))
        content.append(Table([tr("Medida"), tr("Valor"), tr("Confiança")], rows, [False, True, False]))
        content.append(Paragraph(" ".join(filter(None, (method_note(phase, result), trust_note(result)))), 'note'))
    return content


def _objects(block, source, page):
    ready, content = _measured_phases(block, source)
    for phase, result in ready:
        pores = result.analysis.pores
        kept = [i for i in range(len(result.analysis)) if i + 1 not in result.ignored]      # Do maior ao menor
        shown = kept[:block['count']]
        header, columns = [tr("Nº")], [[str(i + 1) for i in shown]]
        numeric = [True]
        for item in object_items(result.unit):
            option = choice(block, item)
            if not option['on']:
                continue
            if item.key == 'situation':
                header.append(item.title)
                columns.append([situation(pores['cut'][i], pores['slices'][i]) for i in shown])
            else:
                unit = converted(1.0, item.unit, option['unit'])[1]
                header.append(titled(item.title, unit))
                columns.append(["–" if item.key == 'tilt' and pores['layers'][i] < 2 else
                                written(converted(float(pores[item.key][i]), item.unit, option['unit'])[0], option, short)
                                if item.formatted else str(int(pores[item.key][i])) for i in shown])
            numeric.append(item.key != 'situation')
        content.append(Table(header, [list(row) for row in zip(*columns)], numeric))
        r = reliability(result.analysis, result.summary, result.ignored)
        note = tr("Os {n} maiores de {total}.", n=len(shown), total=len(kept)) if len(shown) < len(kept) else \
            tr("Todos os {n} objetos.", n=len(kept))
        if r['count']:
            note += " " + tr("Confiança no volume de cada objeto: {level}. Na forma: {shape}.",
                             level=tr(LEVEL_NAMES[r['volume']]).lower(), shape=tr(LEVEL_NAMES[r['shape']]).lower())
        content.append(Paragraph(f"{note} {method_note(phase, result)}", 'note'))
    return content


def _chart(block, source, page):
    width, fonts = block['width'] / 100, (font_pixels(page, SMALL), page['font'])
    pixels = width * text_width(page)
    if block['chart'] == COLUMN:
        item = next((i for i in source.columns() if i.key == block['column']), None)
        if item is None:
            return [Paragraph(tr("A medida deste gráfico não existe mais. Escolha outra."), 'warning')]
        cells = [cell and converted(*cell, choice(block, item)['unit']) for cell in source.column(item.key)]
        units = {cell[1] for cell in cells if cell}
        if len(units) != 1:
            return [Paragraph(tr("Não há valores de {name} para o gráfico.", name=item.title) if not units else
                              tr("Os valores de {name} têm unidades diferentes.", name=item.title), 'warning')]
        image = report_charts.points_chart([cell and cell[0] for cell in cells], [source.stem(n) for n in source.names],
                                           titled(item.title, min(units)), pixels, *fonts)
        return [Picture(image, width, tr("{name} em cada foto.", name=item.title) + " " + heights_note(source))]
    ready, content = _measured_phases(block, source)
    for phase, result in ready:
        analysis, title = result.analysis, phases.phase_title(phase)
        if block['chart'] == SIZES:
            kept = np.ones(len(analysis), bool)
            kept[[i - 1 for i in result.ignored]] = False
            if not kept.any():
                content.append(Paragraph(tr("Nenhum objeto para mostrar"), 'warning'))
                continue
            image = report_charts.sizes_chart(analysis.pores['diameter'][kept], result.unit, pixels, *fonts)
            level = reliability(analysis, result.summary, result.ignored)['volume']
            caption = tr("{name}: número de objetos por tamanho.", name=title)
        else:
            image = report_charts.layers_chart(result.summary['layer_fraction'], analysis.thickness, result.unit,
                                               tr("Fração em área (%)"), pixels, *fonts)
            level = reliability(analysis, result.summary, result.ignored)['porosity']
            caption = tr("{name}: fração da área em cada camada.", name=title)
        caption += " " + tr("Confiança: {level}.", level=tr(LEVEL_NAMES[level]).lower())
        content.append(Picture(image, width, f"{caption} {method_note(phase, result)}"))
    return content


def overlay(result, layer):
    """(array RGBA, x, y) dos objetos contados na foto, ou None se ela não foi medida."""
    analysis = result.analysis
    layers = analysis.layers.tolist()
    if layer not in layers:
        return None
    i = layers.index(layer)
    kept = ~np.isin(analysis.label[i], list(result.ignored))
    colors = np.zeros((analysis.shape[0] * analysis.shape[1], 4), np.uint8)
    rgb = SEPARATED[neighbour_colors(analysis)[analysis.label[i][kept] - 1]] if analysis.contacts else PORE
    colors[analysis.index[i][kept], :3] = rgb
    colors[analysis.index[i][kept], 3] = 130
    _, (y0, _), (x0, _) = analysis.box
    return colors.reshape(*analysis.shape, 4), x0, y0


def _photo(block, source, page):
    if not source.names:
        return []
    name = block['photo'] if block['photo'] in source.names else source.names[0]
    index, content = source.names.index(name), []
    caption = [tr("Foto {name}.", name=source.stem(name))]
    if block['photo'] and name != block['photo']:
        content.append(Paragraph(tr("A foto {name} foi apagada. Aqui está a primeira.", name=source.stem(block['photo'])), 'warning'))
    height, unit = source.images.height_values()[index], source.images.height_unit()
    if height is not None:
        caption.append(tr("Altura: {height}.", height=f"{significant(height)} {unit}".rstrip()))
    marked = None
    if block['phase'] is not None:
        found = source.phase(block['phase'])
        if found is None or found[1] is None:
            content.append(Paragraph(tr("A fase deste bloco foi apagada. Escolha outra.") if found is None else source.problem(), 'warning'))
        else:
            marked = overlay(found[1], index)
            caption.append(tr("Em cor: {name}. {method}", name=phases.phase_title(found[0]).lower(), method=method_note(*found))
                           if marked else tr("Esta foto está fora da região medida."))
    if any(treatments.applies(step, name) for step in source.images.steps):
        caption.append(tr("Com os tratamentos do projeto."))
    scale = source.volume.scale_manager
    pixel = (scale.scale_x, scale.unit_x) if block['bar'] and scale.unit_x in METERS else None
    width = block['width'] / 100
    path = next(f for f in source.images.files() if f.name == name)
    image = report_charts.photo(to_qimage(photos.read(path)), width * text_width(page), font_pixels(page, SMALL), page['font'],
                                pixel, marked)
    return [*content, Picture(image, width, " ".join(caption))]


def view_facts(volume):
    """O que a vista mostra, anotado na hora em que ela é feita: a imagem não acompanha as mudanças."""
    scale = volume.scale_manager
    threshold = {**volume.own_layers(), None: volume.threshold_spin.value()}
    return {'voxels': volume.btn_voxel_mode.isChecked(), 'threshold': threshold[None], 'own': len(threshold) - 1,
            'inverted': volume.voxel_inverted, 'exaggeration': scale.exaggeration if scale.z_is_known else None,
            'cuts': {axis: [float(v) for v in cut] for axis, cut in volume.cut_ranges.items()}}


def view_caption(facts):
    if facts['voxels']:
        text = (tr("Voxels do que é mais escuro que o tom {tone}.", tone=facts['threshold']) if facts['inverted'] else
                tr("Voxels do que tem tom {tone} ou mais claro.", tone=facts['threshold']))
        if facts['own']:
            text += " " + tr("Fotos com limiar próprio: {n}.", n=facts['own'])
    else:
        text = tr("Volume com as fotos nas faces.")
    times = facts['exaggeration']
    text += " " + (tr("Z sem proporção definida.") if times is None else tr("Z em proporção real.") if times == 1 else
                   tr("Altura desenhada {times} vezes a real.", times=number(times)))
    cuts = cuts_text(facts['cuts'])
    return text + (" " + tr("Cortes: {cuts}.", cuts=cuts) if cuts else "")


def _view(block, source, page):
    image = source.pictures.get(block['picture'])
    if image is None:
        return [Paragraph(tr("Esta vista ainda não tem imagem. Clique em Refazer a vista."), 'warning')]
    old = [] if block['picture'] not in source.old_views else [Paragraph(
        tr("O projeto mudou depois que esta vista foi feita. Clique em Refazer a vista."), 'warning')]
    return [*old, Picture(image, block['width'] / 100, view_caption(block['facts']))]


def _parameters(block, source, page):
    rows = [list(row) for row in parameter_rows(source)]
    return [Table([tr("Parâmetro"), tr("Valor")], rows, [False, False]), Paragraph(help_window.citation(), 'note')]


def _text(block, source, page):
    return [Paragraph(line.strip()) for line in block['text'].splitlines() if line.strip()]


BUILDERS = {TEXT: _text, SAMPLE: _sample, MEASURES: _measures, RESULTS: _results, SUMMARY: _summary, OBJECTS: _objects,
            CHART: _chart, PHOTO_BLOCK: _photo, VIEW: _view, PARAMETERS: _parameters}


def build(state, source):
    """[[conteúdo]]: o cabeçalho e depois um por bloco. Um bloco com erro não derruba os outros."""
    top = [Heading(state['title'] or source.name or tr("Relatório"), 0)]
    line = " · ".join(filter(None, (state['author'], date.today().strftime(tr("%d/%m/%Y")))))
    parts = [[*top, Paragraph(line, 'note')]]
    for block in state['blocks']:
        try:
            content = BUILDERS[block['kind']](block, source, state['page'])
        except Exception as error:
            print(f"Bloco {block['kind']} do relatório: {error!r}")
            content = [Paragraph(tr("Não foi possível montar este bloco: {error}", error=error), 'warning')]
        titled_block = block['title'] or block['kind'] not in (TEXT, CHART, PHOTO_BLOCK, VIEW)
        parts.append([Heading(block_title(block))] * bool(titled_block) + content)
    return parts


def warnings(parts):
    """Os avisos do conteúdo, para conferir antes de exportar."""
    return [item.text for part in parts for item in part if isinstance(item, Paragraph) and item.kind == 'warning']
