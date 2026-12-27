"""
Medidas com nome e funções do usuário: o que cada nome quer dizer e quanto vale em cada foto.

A escrita das contas está em expressions.py, e os arquivos da biblioteca, em function_library.py.
"""
from collections import deque
from dataclasses import dataclass, replace
from pathlib import Path

from expressions import (MAX_STEPS, STEPS, VALUES, Expression, FormulaError, Many, MissingValue, check_name, convert,
                         rename)
from i18n import mark, tr
from scale import METERS

OWN, NEW = 'values', 'new'      # Medidas da foto, e as da indentação nova na foto em que houve a troca
DEFAULT_UNIT = 'μm'
UNITS = ('px', *METERS)

PHOTO, PROJECT, CONSTANT = 'photo', 'project', 'constant'
TYPES = {PHOTO: mark("Por foto"), PROJECT: mark("Do projeto"), CONSTANT: mark("Constante")}
TYPE_NOTES = {
    PHOTO: mark("Um resultado em cada foto."),
    PROJECT: mark("Um resultado só. Diga de qual foto vem cada medida: 00.d1, top.d1 ou average(all.d1)."),
    CONSTANT: mark("Um valor fixo, sem medidas."),
}

# O que a janela de funções lista: (título, [(texto que entra, descrição)])
REFERENCE = (
    (mark("Prefixos de foto"), (
        ('prev.', mark("Foto anterior na lista. prev(2) é a de duas antes.")),
        ('next.', mark("Foto seguinte na lista. next(3) é a de três depois.")),
        ('top.', mark("Primeira foto da lista.")),
        ('bot.', mark("Última foto da lista.")),
        ('all.', mark("Todas as fotos, dentro de average, sum e outras.")),
        ('[00].', mark("A foto com este nome. Os colchetes são opcionais em nomes só com letras, números e _.")),
    )),
    (mark("Várias fotos ou valores"), (
        ('average()', mark("Média: average(d1; d2) ou average(all.d1).")),
        ('median()', mark("Mediana: o valor do meio.")),
        ('std()', mark("Desvio padrão da amostra.")),
        ('sum()', mark("Soma.")),
        ('min()', mark("Menor valor.")),
        ('max()', mark("Maior valor.")),
        ('count()', mark("Quantos valores existem.")),
    )),
    (mark("Decisões e unidades"), (
        ('if(; ; )', mark("if(condição; sim; não) escolhe entre dois resultados.")),
        ('error("")', mark("Deixa o resultado vazio e mostra a sua mensagem.")),
        ('px()', mark("O comprimento da medida em pixels da foto atual.")),
    )),
    (mark("Matemática"), (
        ('abs()', mark("Valor sem o sinal.")),
        ('sqrt()', mark("Raiz quadrada.")),
        ('round(; )', mark("round(x; casas) arredonda.")),
        ('exp()', mark("Exponencial: exp(1) é 2,718.")),
        ('ln()', mark("Logaritmo natural.")),
        ('log10()', mark("Logaritmo na base 10.")),
        ('sin()', mark("Seno, com o ângulo em graus.")),
        ('cos()', mark("Cosseno, com o ângulo em graus.")),
        ('tan()', mark("Tangente, com o ângulo em graus.")),
        ('asin()', mark("Arco seno, em graus.")),
        ('acos()', mark("Arco cosseno, em graus.")),
        ('atan()', mark("Arco tangente, em graus.")),
    )),
    (mark("Valores do programa"), (
        ('pi', mark("3,14159…")),
        ('index', mark("Posição da foto na lista. A primeira é 0.")),
        ('height', mark("Altura da foto, já com a troca de indentação.")),
        ('thickness', mark("Espessura da foto no volume.")),
        ('pixel', mark("Tamanho do pixel atual.")),
    )),
)


@dataclass(frozen=True)
class Measure:
    """unit "": um número sem unidade, que só pode ser digitado."""
    name: str
    unit: str = DEFAULT_UNIT
    description: str = ""

    @staticmethod
    def from_dict(data):
        """De um projeto, que pode ter sido mudado à mão. ValueError se não é uma medida."""
        unit = data.get('unit') or ""
        if unit not in ('', *UNITS):
            raise ValueError(f"unidade desconhecida: {unit}")
        check_name(str(data['name']))
        return Measure(str(data['name']), unit, str(data.get('description') or ""))


@dataclass(frozen=True)
class Function:
    """unit "": a das medidas usadas. arguments: nomes; com eles, a função só vale dentro de outra."""
    name: str
    text: str
    type: str = PHOTO
    arguments: tuple = ()
    unit: str = ""
    description: str = ""

    def as_dict(self):
        return {'name': self.name, 'type': self.type, 'arguments': list(self.arguments), 'unit': self.unit,
                'description': self.description, 'text': self.text}

    @staticmethod
    def from_dict(data):
        """De um projeto ou arquivo, que pode ter sido mudado à mão. ValueError se não é uma função."""
        kind, unit = data.get('type', PHOTO), data.get('unit') or ""
        if kind not in TYPES or unit not in ('', *UNITS):
            raise ValueError(f"tipo ou unidade desconhecidos: {kind}, {unit}")
        return Function(str(data['name']), str(data['text']), kind, tuple(map(str, data.get('arguments') or ())), unit,
                        str(data.get('description') or ""))


@dataclass(frozen=True)
class Value:
    """O resultado de uma conta, com um nome, para conferir. photo None: em todas as fotos, cada uma com as medidas dela."""
    name: str
    text: str               # Como VDepth(a1) * 3
    photo: str = None

    def renamed(self, old, new):
        """Acompanha o nome novo de uma medida ou função."""
        return replace(self, text=rename(self.text, (), old, new))

    def as_dict(self):
        return {'name': self.name, 'text': self.text, 'photo': self.photo}

    @staticmethod
    def from_dict(data):
        photo, text = data.get('photo'), data.get('text')
        if text is None:        # Os primeiros guardavam a função separada do que entra nela
            text, inputs = str(data['function']), "; ".join(map(str, data.get('inputs') or ()))
            text += f"({inputs})" if inputs else ""
        return Value(str(data['name']), str(text), None if photo is None else str(photo))


class Registry:
    """As funções e medidas de um projeto, conferidas. height_function: nome da que calcula a altura, ou None."""

    def __init__(self, functions=(), measures=(), height_function=None):
        self.functions = {f.name: f for f in functions}
        self.measures = {m.name: m for m in measures}
        self.height_function = height_function
        self.expressions, self.errors = {}, {}
        for name, function in self.functions.items():
            try:
                check_name(name)
                if name in self.measures:
                    raise FormulaError(tr("Já existe uma medida chamada {name}.", name=name))
                self._check_arguments(function)
                self.expressions[name] = Expression(function.text, function.arguments)
            except FormulaError as error:
                self.errors[name] = str(error)
        for name in self.expressions:
            try:
                self._check_references(self.functions[name].type, self.references(name))
                self._check_cycle(name)
            except FormulaError as error:
                self.errors[name] = str(error)

    def _check_arguments(self, function):
        if function.arguments and function.type == CONSTANT:
            raise FormulaError(tr("Uma constante não tem argumentos."))
        for argument in function.arguments:
            check_name(argument)
        if len(set(function.arguments)) < len(function.arguments):
            raise FormulaError(tr("Há dois argumentos com o mesmo nome."))

    def references(self, name):
        return self.expressions[name].references if name in self.expressions else []

    def unknown(self, name):
        """Nomes usados pela função que não existem."""
        return list(dict.fromkeys(r.name for r in self.references(name) if not self._exists(r.name)))

    def unknown_in(self, text):
        """O mesmo, para uma conta avulsa, sem os que ela chama como função."""
        return [r.name for r in references_in(text) if not r.called and not self._exists(r.name)]

    def _exists(self, name):
        return name in self.functions or name in self.measures or name in VALUES

    def compile(self, text):
        """A conta de um valor, conferida, para o Evaluator calcular em uma foto."""
        expression = Expression(text, ())
        self._check_references(PHOTO, expression.references)
        return expression

    def _check_references(self, kind, references):
        for reference in references:
            name, other = reference.name, self.functions.get(reference.name)
            if not self._exists(name):
                raise FormulaError(tr("Não existe medida nem função chamada {name}.", name=name))
            if reference.called and (other is None or not other.arguments):
                raise FormulaError(tr("{name} não recebe valores entre parênteses.", name=name))
            if other and other.arguments and not reference.called:
                raise FormulaError(tr("{name} precisa de valores: {name}({arguments}).", name=name,
                                      arguments="; ".join(other.arguments)))
            if kind == CONSTANT and not (name == 'pi' or other and other.type == CONSTANT):
                raise FormulaError(tr("Uma constante só pode usar números e outras constantes."))
            if kind == PROJECT and self._needs_photo(reference):
                if reference.photo and reference.photo[0] in STEPS or reference.called:
                    raise FormulaError(tr("Uma função do projeto não tem uma foto atual. Troque {name}.",
                                          name=reference.label))
                raise FormulaError(tr("Diga de qual foto vem {name}: top.{name}, 00.{name} ou average(all.{name}).",
                                      name=name))

    def _needs_photo(self, reference, seen=()):
        """O valor muda com a foto em que a função está sendo calculada?"""
        if reference.photo:
            return reference.photo[0] in STEPS
        name, function = reference.name, self.functions.get(reference.name)
        if function is None:
            return name not in ('pi', 'pixel')
        if function.arguments:
            return name not in seen and any(self._needs_photo(r, (*seen, name)) for r in self.references(name))
        return function.type == PHOTO

    def _next_names(self, name):
        if name in ('height', 'thickness'):
            return [self.height_function] if self.height_function else []
        return [r.name for r in self.references(name)]

    def _check_cycle(self, name):
        before, queue = {}, deque([name])
        while queue:
            current = queue.popleft()
            for following in self._next_names(current):
                if following == name:
                    path = [name]
                    while current != name:
                        path.insert(0, current)
                        current = before[current]
                    raise FormulaError(tr("Referência circular: {path}.", path=" > ".join([name, *path])))
                if following not in before:
                    before[following] = current
                    queue.append(following)

    def own_measures(self, name):
        """Medidas da própria foto que a função usa, direto ou por outra função, na ordem em que aparecem."""
        return self.measures_in(self.references(name))

    def value_measures(self, value):
        """O mesmo, para um Value."""
        try:
            return self.measures_in(self.compile(value.text).references)
        except FormulaError:
            return []

    def measures_in(self, references):
        found, seen = [], set()

        def visit(references):
            for reference in references:
                if reference.photo is None and reference.name in self.measures and reference.name not in found:
                    found.append(reference.name)
                elif reference.photo is None and reference.name in self.functions and reference.name not in seen:
                    seen.add(reference.name)
                    visit(self.references(reference.name))
        visit(references)
        return found


class Scope:
    """A foto em que uma conta está sendo feita. index None: função do projeto."""
    __slots__ = ('evaluator', 'index', 'group')

    def __init__(self, evaluator, index, group):
        self.evaluator, self.index, self.group = evaluator, index, group

    def step(self, count):
        self.evaluator.step(count)

    def value(self, reference):
        return self._on_photos(reference, self.evaluator.value)

    def pixels(self, reference):
        return self._on_photos(reference, self.evaluator.pixels)

    def to_pixels(self, value):
        return self.evaluator.to_pixels(value)

    def call(self, name, values):
        return self.evaluator.call(name, values, self)

    def _on_photos(self, reference, read):
        evaluator, name = self.evaluator, reference.name
        self.step(1)
        if reference.photo is None:
            return read(name, self.index, self.group)
        if reference.photo != 'all':
            return read(name, evaluator.find(reference.photo, self.index), OWN)
        found = Many()
        for i in range(len(evaluator.names)):
            self.step(1)
            try:
                found.append(read(name, i, OWN))
            except MissingValue as error:
                found.missing = found.missing or error
        if len(found) < len(evaluator.names):
            evaluator.partial[reference.label] = len(found), len(evaluator.names)
        return found


class Evaluator:
    """
    Resultados das funções com as medidas de agora. Vale enquanto nada muda: crie outro depois.

    host dá os valores do programa: names(), measure(Measure, foto, grupo), measure_pixels(nome, foto, grupo),
    pixel, height_unit(), heights_for(evaluator) e thicknesses_for(evaluator). As medidas que faltam são None.
    """

    def __init__(self, registry, host):
        self.registry, self.host = registry, host
        self.names = host.names()
        self.partial = {}       # {all.medida: (fotos com valor, total)} do resultado sendo calculado
        self._steps = 0
        self._saved, self._program = {}, {}

    def result(self, name, index=None, group=OWN):
        """(número, unidade) da função na foto. FormulaError com o motivo se não há resultado."""
        self.fresh()
        self.partial = {}
        value, error = self.attempt(name, index, group)
        if error:
            raise FormulaError(error)
        return value

    def attempt(self, name, index=None, group=OWN):
        """(valor, None) ou (None, motivo), também no meio de outra conta."""
        return self._attempt(lambda: self.value(name, index, group), index)

    def attempt_value(self, value, index):
        """O mesmo, para um Value."""
        self.fresh()
        return self._attempt(lambda: self._calculate(self.registry.compile(value.text), Scope(self, index, OWN)), index)

    def _attempt(self, compute, index):
        try:
            return compute(), None
        except NotMeasured as error:
            return None, error.describe(index, self.names)
        except FormulaError as error:
            return None, str(error)

    def fresh(self):
        """Começa a contar os passos de outro resultado."""
        if self._steps <= MAX_STEPS:    # Depois do limite, nada mais é calculado
            self._steps = 0

    def step(self, count):
        self._steps += count
        if self._steps > MAX_STEPS:
            raise FormulaError(tr("A função faz contas demais."))

    def find(self, photo, index):
        """Posição da foto de um prefixo."""
        if photo == 'top':
            return 0
        if photo == 'bot':
            return len(self.names) - 1
        kind, value = photo
        if kind == 'photo':
            found = [i for i, name in enumerate(self.names) if value in (name, Path(name).stem)]
            if not found:
                raise FormulaError(tr("Não há foto chamada {name}.", name=value))
            if len(found) > 1:
                raise FormulaError(tr("Há mais de uma foto chamada {name}. Escreva também o final: [{file}].",
                                      name=value, file=self.names[found[0]]))
            return found[0]
        target = index - value if kind == 'prev' else index + value
        if not 0 <= target < len(self.names):
            if value == 1:
                raise MissingValue(tr("Não há foto anterior.") if kind == 'prev' else tr("Não há foto seguinte."))
            raise MissingValue(tr("Não há foto {n} posições antes.", n=value) if kind == 'prev' else
                               tr("Não há foto {n} posições depois.", n=value))
        return target

    def _once(self, key, compute):
        """Cada valor é calculado uma vez. Os erros também ficam guardados."""
        if key not in self._saved:
            outer, self.partial = self.partial, {}
            try:
                self._saved[key] = compute(), None, self.partial
            except FormulaError as error:
                self._saved[key] = None, error, self.partial
            self.partial = outer
        value, error, partial = self._saved[key]
        self.partial.update(partial)
        if error:
            raise error.with_traceback(None)
        return value

    def value(self, name, index, group):
        function = self.registry.functions.get(name)
        if function:
            index = index if function.type == PHOTO else None
            return self._once((name, index, group), lambda: self._run(function, Scope(self, index, group)))
        if name in self.registry.measures:
            value = self._once((name, index, group), lambda: self.host.measure(self.registry.measures[name], self.names[index], group))
            if value is None:
                raise NotMeasured(name, index, group)
            return value
        return self._program_value(name, index)

    def _program_value(self, name, index):
        if name == 'pi':
            return 3.141592653589793, ""
        if name == 'index':
            return float(index), ""
        if name == 'pixel':
            x, y, unit = self.host.pixel
            self._check_scale()
            return x, unit
        if name not in self._program:
            steps = self._steps
            self._program[name] = self.host.heights_for(self) if name == 'height' else self.host.thicknesses_for(self)
            self._steps = max(steps, self._steps)
        values = self._program[name]
        if values[index] is None:
            raise MissingValue(tr("Falta a altura da foto {name}.", name=Path(self.names[index]).stem))
        return float(values[index]), self.host.height_unit()

    def _run(self, function, scope, values=()):
        if function.name in self.registry.errors:
            raise FormulaError(self.registry.errors[function.name])
        result = self._calculate(self.registry.expressions[function.name], scope, dict(zip(function.arguments, values)))
        return convert(result, function.unit)

    def _calculate(self, expression, scope, arguments=None):
        try:
            return expression(scope, arguments or {})
        except FormulaError:
            raise
        except (ArithmeticError, ValueError):       # Dividir por zero, raiz de número negativo...
            raise FormulaError(tr("A conta não tem resultado com estes valores.")) from None
        except RecursionError:
            raise FormulaError(tr("A função é longa demais.")) from None

    def call(self, name, values, scope):
        function = self.registry.functions[name]
        if len(values) != len(function.arguments):
            raise FormulaError(tr("Confira quantos valores vão em {name}(…).", name=name))
        self.step(1)
        return self._run(function, scope, values)

    def _check_scale(self):
        x, y, unit = self.host.pixel
        if unit not in METERS:
            raise FormulaError(tr("Defina a escala da foto."))
        if x != y:
            raise FormulaError(tr("O pixel tem tamanhos diferentes em X e Y."))

    def pixels(self, name, index, group):
        if name in self.registry.measures:
            value = self.host.measure_pixels(name, self.names[index], group)
            if value is not None:
                return value, 'px'
        return self.to_pixels(self.value(name, index, group))

    def to_pixels(self, value):
        number, unit = value
        if unit == 'px':
            return value
        if not unit:
            raise FormulaError(tr("px(…) precisa de uma medida de comprimento, e não de um número sem unidade."))
        self._check_scale()
        x, _, own = self.host.pixel
        return convert((number, unit), own)[0] / x, 'px'


class NotMeasured(MissingValue):
    """Uma medida que não foi feita. O aviso só cita a foto quando não é a própria."""

    def __init__(self, name, index, group):
        super().__init__(name)
        self.name, self.index, self.group = name, index, group

    def describe(self, index, names):
        if self.group == NEW:
            return tr("Falta medir {name} na indentação nova.", name=self.name)
        if self.index == index:
            return tr("Falta medir {name}.", name=self.name)
        return tr("Falta medir {name} na foto {photo}.", name=self.name, photo=Path(names[self.index]).stem)


def references_in(text):
    """As medidas e funções que uma conta avulsa usa, ou nenhuma se ela tem erro."""
    try:
        return Expression(text, ()).references
    except FormulaError:
        return []


def explain(name, functions, measures):
    """(como se escreve, descrição) de uma função, medida ou palavra do programa, ou None se o nome não existe."""
    function = next((f for f in functions if f.name == name), None)
    if function:
        return (f"{name}({'; '.join(function.arguments)})" if function.arguments else name), function.description
    measure = next((m for m in measures if m.name == name), None)
    if measure:
        return (f"{name} ({measure.unit})" if measure.unit else name), measure.description
    for _, items in REFERENCE:
        for text, description in items:
            if text.rstrip('.').split('(')[0] == name:
                return text, tr(description)
    return None


def with_dependencies(name, functions, library):
    """Funções da biblioteca que name usa e que ainda não estão em functions, com ela mesma."""
    found, queue = [], [name]
    known = {f.name for f in functions}
    available = {f.name: f for f in library}
    while queue:
        current = queue.pop(0)
        if current in known or current not in available:
            continue
        known.add(current)
        function = available[current]
        found.append(function)
        try:
            queue += [r.name for r in Expression(function.text, function.arguments).references]
        except FormulaError:
            pass
    return found
