"""Alturas a partir dos resultados de uma função em cada foto."""
import re

from expressions import RESERVED, FormulaError, check_name
from functions import DEFAULT_UNIT, UNITS, Function, Measure
from i18n import mark

# O que o resultado da função representa
REMAINING, HEIGHT, REMOVED = 'remaining', 'height', 'removed'
KINDS = {
    REMAINING: mark("Profundidade que resta"),
    HEIGHT: mark("Altura da foto"),
    REMOVED: mark("Espessura removida"),
}
KIND_NOTES = {
    REMAINING: mark("O que ainda resta da marca, como a profundidade de uma indentação. Diminui a cada polimento, "
                    "e a diferença entre duas fotos é o que foi removido."),
    HEIGHT: mark("A posição da foto, medida sempre a partir do mesmo ponto."),
    REMOVED: mark("O que saiu entre a foto anterior e esta. O programa soma tudo, e a primeira foto fica em 0."),
}

DIAGONAL_DIFFERENCE = 0.05  # Entre as duas diagonais de uma indentação Vickers
STEP_OUTLIER = 5            # Quantas vezes o passo comum entre fotos

# Pirâmide de 136° entre faces: a profundidade é diagonal / (2 √2 tan 68°) = diagonal / 7,0006
VICKERS_TEXT = "(d1 + d2) / 14"
VICKERS_MEASURES = ('d1', 'd2')


def is_vickers(function):
    """A conta do modelo, que ganha a conferência das diagonais."""
    text = re.sub(r'\s', '', function.text)
    return re.sub(rf'^{function.name}=', '', text) == VICKERS_TEXT.replace(' ', '')


def diagonals_differ(a, b):
    """As diagonais de uma indentação Vickers deveriam ser quase iguais."""
    return a > 0 and b > 0 and abs(a - b) > DIAGONAL_DIFFERENCE * (a + b) / 2


def heights(kind, results, references):
    """
    Altura de cada foto, ou None onde não dá para saber.

    results: resultado da fórmula em cada foto, ou None.
    references: {posição: resultado da indentação nova, ou None}, nas fotos em que se passou a
        medir outra indentação. A foto liga as duas: a antiga dá a altura dela, e a nova é a
        referência das fotos seguintes.

    Na profundidade que resta, a altura é o próprio resultado até a primeira troca. Depois dela,
    é somada a diferença entre as duas indentações, para a troca não virar um salto.
    """
    if kind == HEIGHT:
        return list(results)
    found = []
    if kind == REMOVED:
        total = 0.0         # Nada foi removido antes da primeira foto
        for i, result in enumerate(results):
            if i:
                total = None if total is None or result is None else total + result
            found.append(total)
        return found
    offset = 0.0
    for i, result in enumerate(results):
        height = None if result is None or offset is None else result + offset
        found.append(height)
        if i in references:
            new = references[i]
            offset = None if height is None or new is None else height - new
    return found


def unusual_steps(values):
    """Posições em que o passo desde a foto anterior é muito maior que o comum, como em um erro de digitação."""
    steps = {i: abs(b - a) for i, (a, b) in enumerate(zip(values, values[1:]), 1) if a is not None and b is not None}
    if len(steps) < 4:
        return []
    ordered = sorted(steps.values())
    middle = len(ordered) // 2
    typical = ordered[middle] if len(ordered) % 2 else (ordered[middle - 1] + ordered[middle]) / 2
    return [i for i, step in steps.items() if typical and step > STEP_OUTLIER * typical]


def upgrade(state, height_unit):
    """
    As fórmulas dos projetos de 26/12/2026 na forma das funções. Elas tinham nomes livres, vírgula
    entre valores, nomes de função em português e medidas na unidade das alturas.
    """
    names = {'mean': 'average', 'media': 'average', 'média': 'average', 'raiz': 'sqrt', 'sen': 'sin'}
    saved = list(state['saved'])
    if state['builtin']:
        saved.append({'name': 'prof', 'text': VICKERS_TEXT, 'kind': REMAINING})
    functions, used, kind = [], None, REMAINING
    variables = []
    for formula in saved:
        text = re.sub(r'\b[^\W\d]\w*(?=\s*\()', lambda m: names.get(m.group(), m.group()), formula['text'])
        text = re.sub(r'(?<!\d),|,(?!\d)', ';', text)
        # Uma medida chamada height ou index agora é uma palavra do programa
        text = re.sub(r'\b[^\W\d]\w*(?!\w*\s*\()', lambda m: free_name(m.group(), ()) if m.group() != 'pi' else 'pi', text)
        words = re.findall(r'\b[^\W\d]\w*(?!\w*\s*\()', text)
        variables += [w for w in words if w != 'pi' and w not in variables]
        functions.append((formula, text))
    variables += [n for photo in state['photos'].values() for group in ('values', 'new') for n in photo[group]
                  if free_name(n, ()) not in variables]
    variables = list(dict.fromkeys(free_name(name, ()) for name in variables))
    converted = []
    for formula, text in functions:
        name = free_name(re.sub(r'\W+', '_', formula['name']).strip('_'), [*variables, *(f.name for f in converted)])
        converted.append(Function(name, text))
        if (formula is saved[-1]) if state['builtin'] else formula['name'] == state['used']:
            used, kind = name, formula['kind']
    # Sem unidade das alturas, o que foi digitado não tinha unidade nenhuma
    typed = any('text' in value for photo in state['photos'].values() for group in ('values', 'new')
                for value in photo[group].values())
    unit = height_unit if height_unit in UNITS else "" if typed else DEFAULT_UNIT
    photos = {photo: {**entry, **{group: {free_name(n, ()): v for n, v in entry[group].items()} for group in ('values', 'new')}}
              for photo, entry in state['photos'].items()}
    return {'height': used, 'kind': kind, 'functions': [f.as_dict() for f in converted],
            'measures': [vars(Measure(name, unit)) for name in variables], 'photos': photos}


def free_name(name, taken):
    """O nome, ou um parecido que possa ser usado."""
    if not name or name[0].isdigit():
        name = f"f_{name}"
    base, n = name, 2
    while name in taken or name.lower() in RESERVED:
        name, n = f"{base}_{n}", n + 1
    try:
        check_name(name)
    except FormulaError:
        return free_name("f", taken)
    return name
