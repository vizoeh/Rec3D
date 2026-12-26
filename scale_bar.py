"""Localiza a barra de escala gravada na foto, para sugerir as duas pontas."""
import numpy as np

from alignment import find_label


def find_scale_bar(gray):
    """
    Procura a linha horizontal da barra dentro da etiqueta branca.
    Retorna ((x0, y), (x1, y)) com as pontas externas da barra, em px, ou None.
    """
    label = find_label(gray)
    if label is None:
        return None
    x, y, w, h = label
    # Na borda da foto, a etiqueta encontrada pode incluir o que está ao lado dela. Se for escuro,
    # a barra pareceria continuar até lá: só valem as colunas com branco
    white = np.flatnonzero((gray[y:y + h, x:x + w] >= 200).mean(axis=0) > 0.3)
    if not len(white):
        return None
    x, w = x + int(white[0]), int(white[-1] - white[0]) + 1
    dark = gray[y:y + h, x:x + w] < 128
    best = (0, 0, 0)
    for row in range(h):
        # Início e fim de cada sequência escura da linha
        edges = np.flatnonzero(np.diff(np.concatenate([[0], dark[row].view(np.int8), [0]])))
        for start, end in zip(edges[::2], edges[1::2]):
            if end - start > best[0]:
                best = (int(end - start), row, int(start))
    length, row, start = best
    # Uma linha de texto não é tão comprida quanto a barra
    if length < 0.3 * w:
        return None
    rows = [r for r in range(h) if dark[r, start:start + length].mean() > 0.95]
    centre = y + (min(rows) + max(rows) + 1) / 2
    return (x + start, centre), (x + start + length, centre)
