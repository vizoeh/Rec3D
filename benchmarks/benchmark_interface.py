"""
Tempo das operações da janela que o usuário espera terminar.

    python benchmarks/benchmark_interface.py PASTA_DO_STACK

Usa uma pasta de usuário temporária: o trabalho aberto no Rec3D não é tocado.
"""
import statistics
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
REPEAT = 5


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    stack = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as home:
        Path.home = classmethod(lambda cls: Path(home))
        from PySide6.QtWidgets import QApplication
        import main as program
        from startup import startup
        startup()
        app = QApplication([])
        window = program.MainWindow()
        window.resize(1366, 700)
        window.show()
        images = window.page_images
        images.open_folder(stack)
        rows = images.imageList.count()

        def volume():
            window.volume_images = None
            window.show_area(program.VOLUME)

        view = window.page_volume

        def gray():
            if not view.manager.is_grayscale:
                images.run_grayscale()
            window.show_area(program.VOLUME)

        def exaggerate():
            view.set_exaggeration(30 if view.scale_manager.exaggeration != 30 else 10)

        def threshold():
            view.histogram.moved.emit(100 if view.threshold_spin.value() != 100 else 150)

        def overlay():
            images.overlayButton.setChecked(True)
            images.update_overlay()

        def next_photo():
            images.imageList.setCurrentRow((images.layer_panel.row() + 1) % rows)

        results = []
        for name, before, run in (
            ("Abrir a pasta", None, lambda: images.open_folder(stack)),
            ("Atualizar a tela depois de um tratamento", None, images.refresh_display),
            ("Mostrar outra foto", None, next_photo),
            ("Conferir se há algo a salvar", None, window.update_saved),
            ("Trocar claro e escuro", None, window.toggle_theme),
            ("Ir ao Volume, com fotos mudadas", None, volume),
            ("Ir ao Volume, sem mudanças", lambda: window.show_area(program.IMAGES),
             lambda: window.show_area(program.VOLUME)),
            ("Mudar o exagero de Z", gray, exaggerate),
            ("Calcular o histograma", gray, view.update_histogram),
            ("Arrastar o limiar no histograma", gray, threshold),
            ("Mostrar outra foto, com a anterior por cima", overlay, next_photo),
        ):
            times = []
            for _ in range(REPEAT):
                if before:
                    before()
                app.processEvents()
                start = time.perf_counter()
                run()
                app.processEvents()
                times.append(time.perf_counter() - start)
            results.append((name, statistics.median(times)))
        size = window.minimumSizeHint()
        window.page_volume.plotter.close()

    print(f"\n{rows} fotos, mediana de {REPEAT} execuções")
    for name, seconds in results:
        print(f"{name:45} {seconds * 1000:8.1f} ms")
    print(f"Menor janela possível: {size.width()} x {size.height()} px")


if __name__ == '__main__':
    main()
