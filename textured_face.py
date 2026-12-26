"""Face retangular do volume, reaproveitada a cada desenho: só muda o que for diferente."""
import numpy as np
import pyvista as pv
from vtkmodules.util.numpy_support import numpy_to_vtk
from vtkmodules.vtkCommonDataModel import vtkImageData


class TexturedFace:
    def __init__(self):
        self.mesh = pv.PolyData(np.zeros((4, 3)), faces=[4, 0, 1, 2, 3])
        self.mesh.active_texture_coordinates = np.zeros((4, 2), np.float32)
        self.texture = pv.Texture()
        self.texture.SetColorModeToDirectScalars()
        self.actor = pv.Actor(mapper=pv.DataSetMapper(self.mesh))
        self.actor.prop.color = 'white'     # A cor do ator multiplica a da textura
        self.actor.prop.lighting = False
        self.actor.SetTexture(self.texture)
        self.key = None
        self._pixels = None     # O VTK usa esta memória sem copiar

    def update(self, corners, crop, key, read):
        """
        Args:
            corners: os 4 cantos no espaço 3D
            crop: (horizontal, vertical) de cada canto na textura, de 0 a 1
            key: identifica a imagem; enquanto não muda, a textura é mantida
            read: função que devolve a imagem, (linhas, colunas) ou com canais
        """
        self.mesh.points = np.array(corners, float)
        self.mesh.active_texture_coordinates = np.column_stack(crop).astype(np.float32)
        if key != self.key:
            self._set_image(read())
            self.key = key

    def _set_image(self, image):
        rows, columns = image.shape[:2]
        self._pixels = np.ascontiguousarray(image)
        scalars = numpy_to_vtk(self._pixels.reshape(rows * columns, -1), deep=False)
        data = vtkImageData()
        data.SetDimensions(columns, rows, 1)
        data.GetPointData().SetScalars(scalars)
        self.texture.SetInputDataObject(data)
