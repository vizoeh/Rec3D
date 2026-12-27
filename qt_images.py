"""Fotos do programa como imagens do Qt."""
import cv2
from PySide6.QtGui import QImage, QPixmap

import photos


def to_qimage(image):
    """BGR ou 1 canal, de qualquer profundidade de bits, para QImage."""
    image = photos.to_uint8(image)
    if image.ndim == 2:
        image = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    height, width = image.shape[:2]
    # copy(): a QImage não pode depender da memória do array
    return QImage(image.tobytes(), width, height, 3 * width, QImage.Format_BGR888).copy()


def photo_pixmap(path):
    """A foto para mostrar na tela, ou uma imagem vazia se ela não abre."""
    try:
        return QPixmap.fromImage(to_qimage(photos.read(path)))
    except ValueError:
        return QPixmap()
