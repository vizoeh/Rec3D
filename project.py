"""
Arquivo de projeto do Rec3D (.rec3d).

É um ZIP comum com:
    project.json   configurações, profundidades e escala
    images/        fotos atuais, já processadas
    backup/        fotos de antes da redução, usadas por Desfazer redução
    uncropped/     fotos atuais sem o recorte, se houver um, para ele poder ser ajustado
    untreated/     fotos sem as etapas de tratamento, se houver alguma, para elas poderem ser mudadas
"""
import json
import os
import shutil
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

import photos
from i18n import tr

VERSION = 1
FOLDERS = ('images', 'backup', 'uncropped', 'untreated')
# PNG e JPG já são comprimidos: comprimir de novo só deixaria o salvamento lento
STORED = {'.png', '.jpg', '.jpeg'}


class ProjectError(Exception):
    """Erro com mensagem pronta para mostrar na tela."""


def save_project(path, state, stack_dir, backup_dir, uncropped_dir, untreated_dir):
    """Grava o projeto. O arquivo anterior só é substituído quando o novo está completo."""
    path = Path(path)
    photos.flush()
    handle, temp = tempfile.mkstemp(suffix='.tmp', prefix=path.stem, dir=path.parent)
    os.close(handle)
    try:
        with zipfile.ZipFile(temp, 'w', zipfile.ZIP_DEFLATED) as package:
            package.writestr('project.json', json.dumps(
                {'version': VERSION, 'state': state}, ensure_ascii=False, indent=2))
            for name, folder in zip(FOLDERS, (stack_dir, backup_dir, uncropped_dir, untreated_dir)):
                for file in sorted(f for f in Path(folder).iterdir() if f.is_file()):
                    method = zipfile.ZIP_STORED if file.suffix.lower() in STORED else zipfile.ZIP_DEFLATED
                    package.write(file, f'{name}/{file.name}', method)
        os.replace(temp, path)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise


def load_project(path, stack_dir, backup_dir, uncropped_dir, untreated_dir):
    """
    Substitui as fotos de trabalho pelas do projeto e devolve o estado salvo.
    O arquivo é lido e conferido por inteiro antes de qualquer foto atual ser apagada.
    """
    targets = dict(zip(FOLDERS, map(Path, (stack_dir, backup_dir, uncropped_dir, untreated_dir))))
    with tempfile.TemporaryDirectory(dir=targets['images'].parent) as temp:
        for name in FOLDERS:
            (Path(temp) / name).mkdir()
        try:
            with zipfile.ZipFile(path) as package:
                content = json.loads(package.read('project.json'))
                version, state = content['version'], content['state']
                if version > VERSION:
                    raise ProjectError(tr("Este projeto foi salvo por uma versão mais nova do Rec3D."))
                for info in package.infolist():
                    parts = PurePosixPath(info.filename).parts
                    # Só aceita pasta/arquivo: um caminho com ".." gravaria fora da pasta
                    if len(parts) == 2 and parts[0] in FOLDERS and parts[1] == Path(parts[1]).name != '..':
                        with package.open(info) as source, open(Path(temp, *parts), 'wb') as target:
                            shutil.copyfileobj(source, target)
        except ProjectError:
            raise
        except (zipfile.BadZipFile, KeyError, TypeError, ValueError) as error:
            raise ProjectError(tr("O arquivo está danificado ou não é um projeto do Rec3D.")) from error

        photos.flush()      # Uma gravação atrasada cairia por cima das fotos do projeto
        for name, folder in targets.items():
            for old in folder.iterdir():
                if old.is_file():
                    old.unlink()
            for new in (Path(temp) / name).iterdir():
                shutil.move(str(new), folder / new.name)
    return state
