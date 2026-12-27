"""
Tempo do relatório com todos os blocos, nas fotos de uma pasta.

    python benchmarks/benchmark_report.py PASTA

Mostra a mediana de 5 execuções, sem contar a medição dos objetos, que está em benchmark_pores.py.
Usa uma pasta de usuário provisória: não mexe em Documentos/Rec3D.
"""
import statistics
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
home = Path(tempfile.mkdtemp())
Path.home = classmethod(lambda cls: home)

from PySide6.QtWidgets import QApplication, QMessageBox

app = QApplication(sys.argv)
for kind in ('information', 'warning', 'critical'):
    setattr(QMessageBox, kind, lambda *args: print(args[2]))

import main
import report
from startup import startup


def median(task):
    times = []
    for _ in range(5):
        start = time.perf_counter()
        task()
        times.append(time.perf_counter() - start)
    return statistics.median(times)


def run(folder):
    startup()
    window = main.MainWindow()
    window.show()
    images, page = window.page_images, window.page_report
    images.open_folder(folder)
    images.run_grayscale()
    window.page_volume.set_pixel_size(0.1, 'μm')
    images.unitCombo.setCurrentIndex(images.unitCombo.findData('μm'))
    images.fill_uniform()
    window.page_volume.threshold_spin.setValue(60)
    page.state['blocks'] = [report.new_block(kind) for kind in report.KINDS if kind != report.VIEW]
    page.add_block(report.VIEW)
    window.show_area(main.REPORT)
    names = len(images.names())
    print(f"{names} fotos, {page.pages.count} páginas")
    print(f"Refazer as páginas na tela: {median(page.refresh):.2f} s")
    for kind in ('pdf', 'docx'):
        path = home / f'r.{kind}'
        print(f"Gravar {kind}: {median(lambda: page.write(kind, path)):.2f} s, {path.stat().st_size / 1e6:.1f} MB")
    print(f"Refazer uma vista 3D: {median(lambda: window.on_volume(lambda: page.shoot(page.block, page.block['look']))):.2f} s")
    print(f"Conferir se há algo a salvar, a cada 1,5 s: {1000 * median(window.signature):.1f} ms")
    window.saved_signature = window.signature()
    window.close()


if __name__ == '__main__':
    run(Path(sys.argv[1]))
