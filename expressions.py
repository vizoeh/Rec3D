"""
Linguagem das funções do usuário: contas, prefixos de foto e if(). Não há comandos nem repetição.

As funções podem vir de um projeto de outra pessoa. Por isso o texto é lido por este arquivo, e
nunca executado como código. Um valor é (número, unidade); a unidade é "" quando não há ou não se sabe.
"""
import math
import re
import statistics
from dataclasses import dataclass

from i18n import tr
from scale import METERS

MAX_LENGTH = 4000           # Caracteres de uma função
MAX_DEPTH = 40              # Contas dentro de contas
MAX_STEPS = 200_000         # Contas para um resultado, para um projeto não travar o programa

STEPS = ('prev', 'next')                        # Podem ter uma distância: prev(2)
PREFIXES = (*STEPS, 'top', 'bot', 'all')
VALUES = ('pi', 'index', 'height', 'thickness', 'pixel')
KEYWORDS = ('and', 'or', 'not')


class FormulaError(ValueError):
    """Erro com mensagem pronta para mostrar na tela."""


class MissingValue(FormulaError):
    """A foto não tem o valor. Em all, ela fica de fora da conta."""


class Many(list):
    """Os valores de all.medida. missing: o erro da primeira foto que ficou de fora, ou None."""
    missing = None


@dataclass(frozen=True)
class Reference:
    """Um nome de fora da função. photo: None, 'top', 'bot', 'all', ('prev', n), ('next', n) ou ('photo', nome)."""
    name: str
    photo: object
    start: int              # Onde o nome está no texto
    called: bool = False

    @property
    def label(self):
        if self.photo is None:
            return self.name
        if isinstance(self.photo, str):
            return f"{self.photo}.{self.name}"
        kind, value = self.photo
        if kind == 'photo':
            return f"{value if re.fullmatch(r'[0-9A-Za-z_]+', value) else f'[{value}]'}.{self.name}"
        return f"{kind}.{self.name}" if value == 1 else f"{kind}({value}).{self.name}"


# Unidades

def common_unit(units):
    """A unidade de valores que se somam ou se comparam. Um número puro combina com qualquer uma."""
    known = list(dict.fromkeys(unit for unit in units if unit))
    if len(known) > 1:
        raise FormulaError(tr("A conta mistura {a} com {b}. Use a mesma unidade nas medidas, ou px(…) para ter pixels.",
                              a=known[0], b=known[1]))
    return known[0] if known else ""


def convert(value, unit):
    """(número, unidade) em outra unidade de comprimento. Um número puro só ganha a unidade."""
    number, own = value
    if not unit or not own or own == unit:
        return number, unit or own
    if own in METERS and unit in METERS:
        return number * METERS[own] / METERS[unit], unit
    raise FormulaError(tr("O resultado está em {a} e deveria estar em {b}.", a=own, b=unit))


# Contas

def _real(number):
    if isinstance(number, complex) or not math.isfinite(number):
        raise FormulaError(tr("A conta não tem resultado com estes valores."))
    return float(number)


def _number(value):
    if isinstance(value, Many):
        raise FormulaError(tr("all só pode ser usado dentro de average, median, std, sum, min, max ou count."))
    if isinstance(value, bool):
        raise FormulaError(tr("Uma comparação só pode ser usada como condição de if."))
    return value


def _condition(value):
    if not isinstance(value, bool):
        raise FormulaError(tr("Falta uma comparação, como d1 > 5."))
    return value


def _multiply(a, b):
    if a[1] and b[1]:
        if a[1] in METERS and b[1] in METERS:
            common_unit((a[1], b[1]))
        return a[0] * b[0], ""
    return a[0] * b[0], a[1] or b[1]


def _divide(a, b):
    if a[1] in METERS and b[1] in METERS:
        common_unit((a[1], b[1]))
    return a[0] / b[0], "" if b[1] else a[1]


def _root(value):
    return math.sqrt(value)


def _round(value, places=(0.0, "")):
    if places[0] != int(places[0]) or abs(places[0]) > 15:
        raise FormulaError(tr("Em round(x; casas), casas é um número inteiro."))
    # Metade para cima, como na escola: o round do Python leva 2,5 para 2
    factor = 10.0 ** int(places[0])
    scaled = abs(value[0]) * factor
    return math.copysign(math.floor(scaled + 0.5 + scaled * 1e-15) / factor, value[0]), value[1]


def _pure(function):
    """Função de um número, com resultado sem unidade."""
    return lambda x: (function(x[0]), "")


def _join(function):
    """Função de vários valores na mesma unidade, que é também a do resultado."""
    return lambda *values: (function([v[0] for v in values]), common_unit(v[1] for v in values))


# nome: (conta, quantidade mínima e máxima de valores)
FUNCTIONS = {
    'abs': (lambda x: (abs(x[0]), x[1]), 1, 1),
    'sqrt': (_pure(_root), 1, 1),
    'round': (_round, 1, 2),
    'exp': (_pure(math.exp), 1, 1),
    'ln': (_pure(math.log), 1, 1),
    'log10': (_pure(math.log10), 1, 1),
    'sin': (_pure(lambda x: math.sin(math.radians(x))), 1, 1),
    'cos': (_pure(lambda x: math.cos(math.radians(x))), 1, 1),
    'tan': (_pure(lambda x: math.tan(math.radians(x))), 1, 1),
    'asin': (_pure(lambda x: math.degrees(math.asin(x))), 1, 1),
    'acos': (_pure(lambda x: math.degrees(math.acos(x))), 1, 1),
    'atan': (_pure(lambda x: math.degrees(math.atan(x))), 1, 1),
}
# Aceitam all.medida ou pelo menos dois valores
GROUPS = {
    'average': _join(statistics.fmean),
    'median': _join(statistics.median),
    'std': _join(statistics.stdev),
    'sum': _join(math.fsum),
    'min': _join(min),
    'max': _join(max),
    'count': lambda *values: (float(len(values)), ""),
}
SPECIAL = ('if', 'error', 'px')
RESERVED = {*PREFIXES, *VALUES, *KEYWORDS, *FUNCTIONS, *GROUPS, *SPECIAL}

_SAME = {'rel_tol': 1e-9, 'abs_tol': 1e-12}     # 0,1 + 0,2 = 0,3, apesar do arredondamento
COMPARISONS = {
    '=': lambda a, b: math.isclose(a, b, **_SAME), '<>': lambda a, b: not math.isclose(a, b, **_SAME),
    '<': lambda a, b: a < b, '>': lambda a, b: a > b, '<=': lambda a, b: a <= b, '>=': lambda a, b: a >= b,
}
SAME_SIGN = {'==': '=', '!=': '<>', '≤': '<=', '≥': '>=', '×': '*', '·': '*', '÷': '/', '−': '-', '**': '^'}

TOKEN = re.compile(r'''
    (?P<space>[^\S\n]+|\#[^\n]*)
  | (?P<line>\n)
  | (?P<text>"[^"\n]*"|“[^”\n]*”)
  | (?P<photo>\[[^\]\n]+\]\s*\.|\w+\.(?=[^\W\d]))
  | (?P<number>\d+(?:[.,]\d+)?(?:[eE][+-]?\d+)?(?!\w))
  | (?P<name>[^\W\d]\w*)
  | (?P<sign><=|>=|<>|!=|==|\*\*|[-+*/^()=<>;,.×·÷−≤≥])
''', re.VERBOSE)
NAME = re.compile(r'[^\W\d]\w*')


def check_name(name):
    """FormulaError se o nome não serve para uma medida, função ou argumento."""
    if not name:
        raise FormulaError(tr("Dê um nome."))
    if not NAME.fullmatch(name):
        raise FormulaError(tr("O nome só pode ter letras, números e _, e começa com uma letra."))
    if name.lower() in RESERVED:
        raise FormulaError(tr("{name} já é uma palavra do programa. Escolha outro nome.", name=name))


@dataclass
class Token:
    kind: str       # 'line', 'text', 'photo', 'number', 'name', 'sign' ou 'end'
    text: str
    start: int


def tokenize(text):
    tokens, position, depth = [], 0, 0
    while position < len(text):
        match = TOKEN.match(text, position)
        if not match:
            raise FormulaError(tr("Não entendi “{text}”.", text=text[position:position + 12].split('\n')[0]))
        kind, content = match.lastgroup, match.group()
        content = SAME_SIGN.get(content, content) if kind == 'sign' else content
        depth += (content == '(') - (content == ')') if kind == 'sign' else 0
        # Dentro de parênteses, a conta pode continuar na outra linha
        if kind != 'space' and not (kind == 'line' and depth > 0):
            tokens.append(Token(kind, content, position))
        position = match.end()
    return tokens


class Expression:
    """
    Texto de uma função já lido. references: nomes de fora que ele usa.

    Pode ter passos intermediários, um por linha (media = (d1 + d2) / 2). A última linha é o resultado.
    """

    def __init__(self, text, arguments=()):
        self.references = []
        self._known = set(arguments)
        self._depth = 0
        if len(text) > MAX_LENGTH:
            raise FormulaError(tr("A função é longa demais."))
        lines = [[]]
        for token in tokenize(text):
            if token.kind == 'line':
                lines.append([])
            else:
                lines[-1].append(token)
        lines = [line for line in lines if line]
        if not lines:
            raise FormulaError(tr("Escreva a conta."))
        self._steps = []        # [(nome ou None, conta)]
        for i, line in enumerate(lines):
            self._tokens, self._at = line + [Token('end', "", len(text))], 0
            target = None
            if len(line) > 1 and line[0].kind == 'name' and line[1].text == '=' and line[1].kind == 'sign':
                target = line[0].text
                check_name(target)
                self._at = 2
            elif i < len(lines) - 1:
                raise FormulaError(tr("Só a última linha é o resultado. Nas outras, dê um nome: passo = …"))
            self._steps.append((target, self._either()))
            if self._next.kind != 'end':
                self._refuse()
            if target:
                self._known.add(target)
        del self._tokens

    def __call__(self, scope, arguments=None):
        """(número, unidade). scope: veja Scope, em functions.py."""
        known, result = dict(arguments or {}), None
        for target, compute in self._steps:
            result = compute(scope, known)
            if target:
                known[target] = result
        number, unit = _number(result)
        return _real(number), unit

    # Leitura, da operação mais fraca para a mais forte

    @property
    def _next(self):
        return self._tokens[self._at]

    def _take(self, *signs):
        """O próximo sinal ou palavra, se for um destes."""
        token = self._next
        if token.kind in ('sign', 'name') and token.text in signs:
            self._at += 1
            return token.text
        return None

    def _refuse(self):
        token = self._next
        if token.kind == 'end':
            raise FormulaError(tr("A conta está incompleta. Confira os parênteses e os sinais."))
        if token.text == ',':
            raise FormulaError(tr("Separe os valores com ponto e vírgula: max(d1; d2)."))
        raise FormulaError(tr("Não esperava “{text}” ali. Confira os sinais e os parênteses.", text=token.text))

    def _expect(self, sign):
        if not self._take(sign):
            self._refuse()

    def _enter(self):
        self._depth += 1
        if self._depth > MAX_DEPTH:
            raise FormulaError(tr("A função é longa demais."))

    def _either(self):
        self._enter()
        parts = [self._both()]
        while self._take('or'):
            parts.append(self._both())
        self._depth -= 1
        return parts[0] if len(parts) == 1 else lambda s, k: any(_condition(part(s, k)) for part in parts)

    def _both(self):
        parts = [self._negation()]
        while self._take('and'):
            parts.append(self._negation())
        return parts[0] if len(parts) == 1 else lambda s, k: all(_condition(part(s, k)) for part in parts)

    def _negation(self):
        if not self._take('not'):
            return self._comparison()
        self._enter()
        value = self._negation()
        self._depth -= 1
        return lambda s, k: not _condition(value(s, k))

    def _comparison(self):
        left = self._sum()
        sign = self._take(*COMPARISONS)
        if not sign:
            return left
        right, compare = self._sum(), COMPARISONS[sign]

        def compute(s, k):
            a, b = _number(left(s, k)), _number(right(s, k))
            common_unit((a[1], b[1]))
            return compare(a[0], b[0])
        return compute

    def _sum(self):
        parts = [(1, self._product())]
        while sign := self._take('+', '-'):
            parts.append((1 if sign == '+' else -1, self._product()))
        if len(parts) == 1:
            return parts[0][1]

        def compute(s, k):
            s.step(len(parts))
            total, unit = 0.0, ""
            for sign, part in parts:
                number, own = _number(part(s, k))
                unit = common_unit((unit, own))
                total += sign * number
            return total, unit
        return compute

    def _product(self):
        first, rest = self._signed(), []
        while sign := self._take('*', '/'):
            rest.append((_multiply if sign == '*' else _divide, self._signed()))
        if not rest:
            return first

        def compute(s, k):
            s.step(len(rest))
            value = _number(first(s, k))
            for operation, part in rest:
                value = operation(value, _number(part(s, k)))
            return value
        return compute

    def _signed(self):
        sign = self._take('+', '-')
        if not sign:
            return self._power()
        self._enter()
        value = self._signed()
        self._depth -= 1

        def compute(s, k):
            number, unit = _number(value(s, k))
            return (-number if sign == '-' else number), unit
        return compute

    def _power(self):
        base = self._atom()
        if not self._take('^'):
            return base
        self._enter()
        exponent = self._signed()       # 2^-1 e 2^3^2, da direita para a esquerda
        self._depth -= 1

        def compute(s, k):
            (a, unit), (b, _) = _number(base(s, k)), _number(exponent(s, k))
            return _real(a ** b), unit if b == 1 else ""
        return compute

    def _atom(self):
        token = self._next
        self._at += 1
        if token.kind == 'number':
            number = _real(float(token.text.replace(',', '.')))
            return lambda s, k: (number, "")
        if token.kind == 'photo':
            return self._photo(token.text[:-1].strip())
        if token.kind == 'name' and token.text not in KEYWORDS:
            if token.text in STEPS and self._next.text == '(':
                return self._distance(token.text)
            if token.text in PREFIXES:
                raise FormulaError(tr("Depois de {name}, escreva um ponto e a medida: {name}.d1", name=token.text))
            return self._call(token) if self._take('(') else self._name(token)
        if token.text == '(':
            value = self._either()
            self._expect(')')
            return value
        self._at -= 1
        if token.kind == 'text':
            raise FormulaError(tr('Um texto entre aspas só pode ser usado em error("…").'))
        self._refuse()

    def _distance(self, prefix):
        self._expect('(')
        token = self._next
        if token.kind != 'number' or not token.text.isdigit() or not int(token.text):
            raise FormulaError(tr("Em {name}(2).d1, a distância é um número inteiro, a partir de 1.", name=prefix))
        self._at += 1
        self._expect(')')
        self._expect('.')
        return self._from_photo((prefix, int(token.text)))

    def _photo(self, name):
        if name in STEPS:
            return self._from_photo((name, 1))
        if name in PREFIXES:
            return self._from_photo(name)
        return self._from_photo(('photo', name[1:-1].strip() if name.startswith('[') else name))

    def _from_photo(self, photo):
        token = self._next
        if token.kind != 'name' or token.text in KEYWORDS:
            self._refuse()
        self._at += 1
        if self._next.text == '(':
            raise FormulaError(tr("O prefixo vai dentro dos parênteses: {name}(prev.d1).", name=token.text))
        return self._refer(token, photo)

    def _name(self, token):
        name = token.text
        if name in self._known:
            return lambda s, k: k[name]
        if name in FUNCTIONS or name in GROUPS or name in SPECIAL:
            raise FormulaError(tr("{name} é uma função: use {name}(…).", name=name))
        return self._refer(token, None)

    def _refer(self, token, photo):
        reference = Reference(token.text, photo, token.start)
        self.references.append(reference)
        return lambda s, k: s.value(reference)

    def _arguments(self):
        found = []
        if not self._take(')'):
            found.append(self._either())
            while self._take(';'):
                found.append(self._either())
            self._expect(')')
        return found

    def _call(self, token):
        name = token.text
        if name == 'error':
            text = self._next
            if text.kind != 'text':
                raise FormulaError(tr('Escreva a mensagem entre aspas: error("Confira a medida").'))
            self._at += 1
            self._expect(')')

            def fail(s, k):
                raise MissingValue(text.text[1:-1] or tr("Sem resultado."))
            return fail

        before = len(self.references)
        first, parts = self._next, self._arguments()
        if name in GROUPS:
            if not parts:
                self._wrong_count(name)
            return self._group(name, parts)
        least, most = {'if': (3, 3), 'px': (1, 1)}.get(name) or FUNCTIONS.get(name, (None, 0, None))[1:]
        if len(parts) < least or (most and len(parts) > most):
            self._wrong_count(name)
        if name == 'if':
            condition, yes, no = parts
            return lambda s, k: (yes if _condition(condition(s, k)) else no)(s, k)
        if name == 'px':
            # Uma medida sozinha é lida direto em px, mesmo sem escala: px(00.NM)
            alone = self.references[before:] if first.kind in ('name', 'photo') else []
            size = self._at - 1 - self._tokens.index(first)
            if len(alone) == 1 and size == {'photo': 2, 'name': 1}[first.kind] or (
                    len(alone) == 1 and size == 6 and first.text in STEPS):
                return lambda s, k: s.pixels(alone[0])
            return lambda s, k: s.to_pixels(_number(parts[0](s, k)))
        if name in FUNCTIONS:
            function = FUNCTIONS[name][0]

            def compute(s, k):
                s.step(1)
                return function(*(_number(part(s, k)) for part in parts))
            return compute
        reference = Reference(name, None, token.start, called=True)
        self.references.append(reference)
        return lambda s, k: s.call(name, [part(s, k) for part in parts])

    def _wrong_count(self, name):
        raise FormulaError(tr("Confira quantos valores vão em {name}(…).", name=name))

    def _group(self, name, parts):
        function = GROUPS[name]

        def compute(s, k):
            values, grouped, missing = [], False, None
            for part in parts:
                value = part(s, k)
                if isinstance(value, Many):
                    values += value
                    grouped, missing = True, missing or value.missing
                else:
                    values.append(_number(value))
            s.step(len(values))
            if not grouped and len(values) < 2:
                raise FormulaError(tr("{name}(…) precisa de all ou de dois valores separados por ponto e vírgula.", name=name))
            if not values and missing and name != 'count':
                raise missing
            if name != 'count' and len(values) < (2 if name == 'std' else 1):
                raise MissingValue(tr("Faltam valores para {name}(…).", name=name))
            return function(*values)
        return compute


def rename(text, arguments, old, new):
    """O texto com outro nome para uma medida ou função. Se ele tem erro, volta como estava."""
    try:
        references = Expression(text, arguments).references
    except FormulaError:
        return text
    for start in sorted({r.start for r in references if r.name == old}, reverse=True):
        text = text[:start] + new + text[start + len(old):]
    return text
