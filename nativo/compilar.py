"""
Compila nativo/voxel_mesh.cpp para o sistema atual, na pasta principal do programa.

Uso: python nativo/compilar.py

Precisa de um compilador C++: no Windows, o MinGW-w64 (g++) ou o Visual Studio, pelo
"x64 Native Tools Command Prompt"; no Linux e no macOS, o g++ ou o clang++.
Só é necessário depois de mudar o .cpp: o arquivo pronto para Windows já vem no programa,
e sem ele o Rec3D usa a versão em NumPy, mais lenta.
"""
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCE = HERE / 'voxel_mesh.cpp'
# -static: o arquivo não depende das bibliotecas do MinGW
GCC = ['-std=c++17', '-O3', '-shared', '-fvisibility=hidden']


def command(output, compiler=None):
    compiler = compiler or next((c for c in ('g++', 'clang++', 'cl') if shutil.which(c)), None)
    if compiler is None:
        raise SystemExit("Nenhum compilador C++ foi encontrado.")
    if Path(compiler).stem == 'cl':
        return [compiler, '/nologo', '/std:c++17', '/O2', '/EHsc', '/LD', str(SOURCE), f'/Fe:{output}']
    system = ['-static', '-s'] if output.suffix == '.dll' else ['-fPIC', '-pthread']
    return [compiler, *GCC, *system, str(SOURCE), '-o', str(output)]


if __name__ == '__main__':
    sys.path.insert(0, str(HERE.parent))
    from voxel_native import LIBRARY
    subprocess.run(command(LIBRARY), check=True, cwd=HERE)
    print(f"Gravado: {LIBRARY}")
