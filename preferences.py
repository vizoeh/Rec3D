"""Preferências que continuam entre uma abertura e outra: modo escuro, idioma e projetos recentes."""
import json
from pathlib import Path

MAX_RECENT = 6
DEFAULTS = {'dark': False, 'language': None, 'recent': [], 'report': None}
# language None: o do computador. report: o modelo de relatório dos projetos novos (report.template)


def _file():
    # Na raiz de Documents/Rec3D, que o startup() não limpa
    return Path.home() / 'Documents' / 'Rec3D' / 'preferences.json'


def load():
    try:
        saved = json.loads(_file().read_text(encoding='utf-8'))
        recent = [r for r in saved.get('recent', []) if isinstance(r, dict) and r.get('path')]
        return {'dark': bool(saved.get('dark')), 'language': saved.get('language'), 'recent': recent,
                'report': saved['report'] if isinstance(saved.get('report'), dict) else None}
    except (OSError, ValueError, AttributeError, TypeError):
        return {**DEFAULTS, 'recent': []}


def save(**changes):
    """Grava as mudanças. Uma falha aqui não pode atrapalhar o trabalho."""
    try:
        _file().parent.mkdir(parents=True, exist_ok=True)
        _file().write_text(json.dumps({**load(), **changes}, ensure_ascii=False, indent=2), encoding='utf-8')
    except OSError as error:
        print(f"Preferências não gravadas: {error}")


def add_recent(path, info, thumbnail):
    """Põe o projeto no topo da lista. info: {'images', 'heights'}. thumbnail: JPEG em base64."""
    path = str(Path(path).resolve())
    others = [r for r in load()['recent'] if r['path'] != path]
    save(recent=[{'path': path, 'info': info, 'thumbnail': thumbnail}, *others][:MAX_RECENT])


def remove_recent(path):
    save(recent=[r for r in load()['recent'] if r['path'] != path])
