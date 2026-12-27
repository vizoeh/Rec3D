"""
Idiomas do programa. No código, os textos ficam em português dentro de tr():

    tr("Salvar projeto")
    tr("{n} de {total} alturas", n=3, total=10)     # Nunca tr(f"...")

As traduções ficam em assets/idiomas/CODIGO.json. Texto sem tradução aparece em inglês e,
se também faltar, em português. Um .json em Documentos/Rec3D/idiomas também vale, sem
precisar do código. Comandos:

    python i18n.py novo es "Español"    Cria o arquivo de um idioma, com tudo por traduzir
    python i18n.py atualizar            Põe os textos novos em todos os arquivos e tira os que saíram
    python i18n.py                      Mostra o que falta em cada idioma
"""
import ast
import json
import string
import sys
from pathlib import Path

ROOT = Path(__file__).parent
FOLDER = ROOT / 'assets' / 'idiomas'
SOURCE = 'pt'       # Idioma dos textos no código
FALLBACK = 'en'
PORTUGUESE = {'name': 'Português', 'decimal': ',', 'texts': {}}

_code = SOURCE
_decimal = PORTUGUESE['decimal']
_texts = {}


def _folders():
    # A do usuário vem depois, para poder corrigir uma tradução do programa
    return FOLDER, Path.home() / 'Documents' / 'Rec3D' / 'idiomas'


def read(path):
    """Conteúdo de um arquivo de idioma. ValueError se não for um."""
    data = json.loads(Path(path).read_text(encoding='utf-8-sig'))   # O Bloco de Notas pode gravar o BOM
    if not isinstance(data, dict) or not isinstance(data.get('texts'), dict):
        raise ValueError('falta a lista "texts"')
    return {'name': str(data.get('name') or Path(path).stem), 'decimal': str(data.get('decimal') or '.'),
            'texts': {k: v for k, v in data['texts'].items() if isinstance(v, str) and v.strip()}}


def languages():
    """{código: idioma} de tudo o que há, com o português primeiro. Arquivo com erro é ignorado."""
    found = {SOURCE: PORTUGUESE}
    for folder in _folders():
        for path in sorted(folder.glob('*.json')):
            try:
                language = read(path)
            except (OSError, ValueError) as error:
                print(f"Idioma ignorado, {path.name}: {error}")
                continue
            if path.stem != SOURCE:
                before = found.get(path.stem, {'texts': {}})['texts']
                found[path.stem] = {**language, 'texts': {**before, **language['texts']}}
    return found


def choose(saved, system):
    """Idioma ao abrir: o escolhido antes; senão o do computador (como "pt_BR"); senão o inglês."""
    available = languages()
    for code in (saved, system, (system or '').split('_')[0], FALLBACK):
        if code in available:
            return code
    return SOURCE


def use(code):
    """Troca o idioma dos próximos tr(). Textos que já estão na tela não mudam sozinhos."""
    global _code, _decimal, _texts
    available = languages()
    _code = code if code in available else SOURCE
    _decimal = available[_code]['decimal']
    _texts = {}
    if _code != SOURCE:
        _texts = {**available.get(FALLBACK, PORTUGUESE)['texts'], **available[_code]['texts']}


def current():
    return _code


def decimal():
    """Separador decimal do idioma atual."""
    return _decimal


def tr(text, /, **values):
    """O texto no idioma atual, com os {campos} preenchidos."""
    translated = _texts.get(text, text)
    if not values:
        return translated
    try:
        return translated.format(**values)
    except (KeyError, IndexError, ValueError):      # Campo escrito errado na tradução
        return text.format(**values)


def mark(text):
    """
    Marca para tradução um texto que ainda não vai para a tela, sem traduzir: constantes do
    módulo e valores gravados no projeto. Ao mostrar, use tr(variavel).
    """
    return text


# Manutenção dos arquivos

def fields(text):
    """Nomes dos {campos} do texto."""
    return {name for _, name, _, _ in string.Formatter().parse(text) if name is not None}


def source_texts(folder=ROOT):
    """Textos dentro de tr() e mark() no código, na ordem em que aparecem."""
    texts = {}
    for path in sorted(folder.glob('*.py')):
        for node in ast.walk(ast.parse(path.read_text(encoding='utf-8-sig'))):
            if not (isinstance(node, ast.Call) and node.args and isinstance(node.func, ast.Name)
                    and node.func.id in ('tr', 'mark')):
                continue
            argument = node.args[0]
            if isinstance(argument, ast.JoinedStr):
                raise ValueError(f'{path.name}:{node.lineno}: use tr("... {{campo}}", campo=valor), sem f"..."')
            if isinstance(argument, ast.Constant) and isinstance(argument.value, str):
                texts[argument.value] = f"{path.name}:{node.lineno}"
    return texts


def problems(path, texts):
    """(sem tradução, campos errados, que saíram do código) de um arquivo."""
    translated = read(path)['texts']
    return ([t for t in texts if t not in translated],
            [t for t in texts if t in translated and not _same_fields(t, translated[t])],
            [t for t in translated if t not in texts])


def _same_fields(text, translation):
    try:
        return fields(text) == fields(translation)
    except ValueError:      # Chave aberta e não fechada
        return False


def write(path, name, decimal_point, texts, translated):
    data = {'name': name, 'decimal': decimal_point, 'texts': {t: translated.get(t, '') for t in texts}}
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def main(arguments):
    texts = source_texts()
    if arguments[:1] == ['novo'] and len(arguments) == 3:
        from PySide6.QtCore import QLocale
        code, name = arguments[1:]
        path = FOLDER / f'{code}.json'
        if code == SOURCE or path.exists():
            return f"O idioma {code} já existe."
        FOLDER.mkdir(parents=True, exist_ok=True)
        write(path, name, QLocale(code).decimalPoint(), texts, {})
        print(f"Criado: {path}\nPreencha os {len(texts)} textos vazios. O idioma já aparece no programa.")
    elif arguments == ['atualizar']:
        for path in sorted(FOLDER.glob('*.json')):
            language = read(path)
            write(path, language['name'], language['decimal'], texts, language['texts'])
    elif arguments:
        return __doc__
    for path in sorted(FOLDER.glob('*.json')):
        missing, wrong, unused = problems(path, texts)
        print(f"{path.stem}: {len(texts) - len(missing)} de {len(texts)} textos traduzidos")
        for title, items in (("Falta traduzir", missing), ("Campos { } diferentes", wrong), ("Saiu do código", unused)):
            for item in items:
                print(f"  {title}: {item!r}")


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
