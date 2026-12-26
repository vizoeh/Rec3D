"""
Altura de cada foto calculada a partir de medidas com nome (d1, d2...) e de uma fórmula.

As fórmulas podem vir de um projeto de outra pessoa: só contas são aceitas, nunca código.
"""
import ast
import math
import re
from dataclasses import dataclass

from i18n import mark, tr

# O que o resultado da fórmula representa
REMAINING, HEIGHT, REMOVED = 'remaining', 'height', 'removed'
KINDS = {
    REMAINING: mark("Profundidade que resta"),
    HEIGHT: mark("Altura da foto"),
    REMOVED: mark("Espessura removida"),
}

MAX_LENGTH = 300            # Caracteres de uma fórmula
MAX_DEPTH = 40              # Contas dentro de contas
DIAGONAL_DIFFERENCE = 0.05  # Entre as duas diagonais do modelo Vickers
STEP_OUTLIER = 5            # Quantas vezes o passo comum entre fotos

CONSTANTS = {'pi': math.pi}


def _mean(*values):
    return sum(values) / len(values)


# nome: (função, quantidade mínima e máxima de valores)
FUNCTIONS = {
    'sqrt': (math.sqrt, 1, 1), 'raiz': (math.sqrt, 1, 1),
    'abs': (abs, 1, 1),
    'min': (min, 2, None), 'max': (max, 2, None),
    'mean': (_mean, 2, None), 'media': (_mean, 2, None), 'média': (_mean, 2, None),
    'sin': (lambda x: math.sin(math.radians(x)), 1, 1), 'sen': (lambda x: math.sin(math.radians(x)), 1, 1),
    'cos': (lambda x: math.cos(math.radians(x)), 1, 1),
    'tan': (lambda x: math.tan(math.radians(x)), 1, 1),
}
OPERATORS = {
    ast.Add: lambda a, b: a + b, ast.Sub: lambda a, b: a - b, ast.Mult: lambda a, b: a * b,
    ast.Div: lambda a, b: a / b, ast.Pow: lambda a, b: a ** b,
}
SIGNS = {ast.UAdd: lambda a: a, ast.USub: lambda a: -a}


class FormulaError(ValueError):
    """Erro com mensagem pronta para mostrar na tela."""


def _python_text(text):
    """A fórmula como o usuário escreve (vírgula decimal, ^ e ;) na forma que o ast entende."""
    result, stack, i = [], [], 0
    while i < len(text):
        char = text[i]
        if char == '(':
            # Parêntese logo depois de um nome é de função
            stack.append(bool(re.search(r'\w\s*$', text[:i])))
        elif char == ')' and stack:
            stack.pop()
        number = re.match(r'\d+,\d+', text[i:]) if not re.search(r'[\w.,]$', text[:i]) else None
        if number:
            if any(stack):      # max(3,4) pode ser um número ou dois: não dá para adivinhar
                raise FormulaError(tr("Dentro de uma função, separe os valores com ponto e vírgula "
                                      "e use ponto nos decimais: max(d1; 2.5)"))
            result.append(number.group().replace(',', '.'))
            i += number.end()
            continue
        result.append('**' if char == '^' else ',' if char == ';' and any(stack) else char)
        i += 1
    return ''.join(result).strip()


class Expression:
    """Uma conta já conferida. variables: nomes das medidas, na ordem em que aparecem."""

    def __init__(self, text):
        self.variables = []
        if not text.strip():
            raise FormulaError(tr("Escreva a fórmula."))
        if len(text) > MAX_LENGTH:
            raise FormulaError(tr("A fórmula é longa demais."))
        try:
            tree = ast.parse(_python_text(text), mode='eval').body
        except FormulaError:
            raise
        except (SyntaxError, ValueError, RecursionError, MemoryError):
            raise FormulaError(tr("Não entendi a fórmula. Confira os parênteses e os sinais.")) from None
        self._compute = self._build(tree, 0)
        if not self.variables:
            raise FormulaError(tr("Use pelo menos uma medida na fórmula, como d1."))

    def _build(self, node, depth):
        """Função(valores) que faz a conta do nó. Tudo o que não está nas listas acima é recusado."""
        if depth > MAX_DEPTH:
            raise FormulaError(tr("A fórmula é longa demais."))
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            # Como float, 9^9^9 dá erro na hora em vez de travar o programa
            try:
                value = float(node.value)
            except OverflowError:
                raise FormulaError(tr("A fórmula tem um número grande demais.")) from None
            return lambda values: value
        if isinstance(node, ast.Name):
            name = node.id
            if name in CONSTANTS:
                return lambda values: CONSTANTS[name]
            if name in FUNCTIONS:
                raise FormulaError(tr("{name} é uma função: use {name}(…).", name=name))
            if name not in self.variables:
                self.variables.append(name)
            return lambda values: values[name]
        if isinstance(node, ast.BinOp) and type(node.op) in OPERATORS:
            operation = OPERATORS[type(node.op)]
            left, right = self._build(node.left, depth + 1), self._build(node.right, depth + 1)
            return lambda values: operation(left(values), right(values))
        if isinstance(node, ast.UnaryOp) and type(node.op) in SIGNS:
            sign, value_of = SIGNS[type(node.op)], self._build(node.operand, depth + 1)
            return lambda values: sign(value_of(values))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and not node.keywords:
            name = node.func.id
            if name not in FUNCTIONS:
                raise FormulaError(tr("Não conheço a função {name}.", name=name))
            function, least, most = FUNCTIONS[name]
            if len(node.args) < least or (most and len(node.args) > most):
                raise FormulaError(tr("Confira quantos valores vão em {name}(…).", name=name))
            arguments = [self._build(argument, depth + 1) for argument in node.args]
            return lambda values: function(*(argument(values) for argument in arguments))
        raise FormulaError(tr("A fórmula só aceita números, medidas, + − * / ^ e as funções da lista."))

    def __call__(self, values):
        """Resultado para {medida: número}. FormulaError se a conta não existe (dividir por zero, por exemplo)."""
        try:
            result = self._compute({name: float(value) for name, value in values.items()})
        except (ZeroDivisionError, OverflowError, ValueError, TypeError):
            result = None
        # Uma potência fracionária de número negativo dá um número complexo
        if not isinstance(result, float) or not math.isfinite(result):
            raise FormulaError(tr("A conta não tem resultado com estes valores."))
        return result


@dataclass(frozen=True)
class Formula:
    name: str
    text: str
    kind: str
    key: str = ''       # Só dos modelos do programa, que não podem ser editados

    def __post_init__(self):
        if self.kind not in KINDS:
            raise FormulaError(tr("Escolha o que a fórmula calcula."))
        object.__setattr__(self, 'expression', Expression(self.text))

    @property
    def variables(self):
        return self.expression.variables


# Pirâmide de 136° entre faces: a profundidade é diagonal / (2 √2 tan 68°) = diagonal / 7,0006
VICKERS = Formula(mark("Vickers"), "(d1 + d2) / 2 / 7", REMAINING, 'vickers')


def diagonals_differ(formula, values):
    """As diagonais de uma indentação Vickers deveriam ser quase iguais."""
    if formula.key != VICKERS.key:
        return False
    a, b = values['d1'], values['d2']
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
