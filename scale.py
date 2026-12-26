"""Escala do volume: tamanho do pixel, unidade das alturas e exagero de Z."""
import math

METERS = {'nm': 1e-9, 'μm': 1e-6, 'mm': 1e-3, 'cm': 1e-2}
AUTO_HEIGHT = 0.25      # Altura desenhada no exagero automático, em relação ao maior lado
SAME_PLANE = 1e-3       # Diferença em Z, em px internos, até a qual dois pontos estão no mesmo plano
FLAT = 0.1              # Abaixo disto, a proporção real fica fina demais para ver as camadas


class ScaleManager:
    """
    As medidas usam só o tamanho real: scale_x e scale_y (unidade por px da foto) e as alturas digitadas.
    O exagero muda apenas a altura desenhada.
    """

    def __init__(self):
        self.scale_x = self.scale_y = 1.0
        self.unit_x = self.unit_y = "px"
        self.z_step = 1.0           # Alturas por px interno do volume
        self.height_unit = ""       # Vazio: o usuário não disse a unidade das alturas
        self.exaggeration = 1.0

    def set_scale(self, axis, size, unit):
        """axis: 'x' ou 'y'. size: unidades por px."""
        setattr(self, f'scale_{axis}', float(size))
        setattr(self, f'unit_{axis}', unit)

    @property
    def z_is_known(self):
        """Dá para saber a proporção real entre Z e a foto?"""
        return self.unit_x in METERS and self.height_unit in METERS

    def pixels_per_height(self):
        """Quantos px da foto têm o tamanho de 1 unidade de altura. Sem as unidades, 1."""
        if not self.z_is_known:
            return 1.0
        return METERS[self.height_unit] / METERS[self.unit_x] / self.scale_x

    def z_factor(self):
        """Quanto esticar o volume em Z ao desenhar, já com o exagero."""
        return self.z_step * self.pixels_per_height() * self.exaggeration

    def auto_exaggeration(self, depth, side):
        """
        Valor redondo (1, 2, 5, 10...) que deixa as camadas visíveis.
        depth: altura do volume em px internos; side: maior lado da foto em px.
        """
        ratio = depth * self.z_step * self.pixels_per_height() / side
        if not ratio or (self.z_is_known and ratio >= FLAT):
            return 1.0
        wanted = AUTO_HEIGHT / ratio
        power = 10.0 ** math.floor(math.log10(wanted))
        return min((n * power for n in (1, 2, 5, 10)), key=lambda n: abs(math.log(n / wanted)))

    def real_sizes(self, thicknesses):
        """(dx, dy, espessuras, unidade) reais, na unidade de X. None se falta alguma unidade."""
        if not self.z_is_known or self.unit_y not in METERS:
            return None
        unit = METERS[self.unit_x]
        height = self.z_step * METERS[self.height_unit] / unit
        return (self.scale_x, self.scale_y * METERS[self.unit_y] / unit,
                [float(t) * height for t in thicknesses], self.unit_x)

    def measure(self, dx, dy, dz):
        """
        Distâncias em px internos do volume. Devolve {'x': (valor, unidade), ..., 'total': ...}.
        'plane' é a distância vista de cima, só com X e Y. O total é None quando as unidades não podem
        ser somadas; com os dois pontos no mesmo plano, ele não depende da unidade das alturas.
        """
        real = self.real_sizes([dz])
        plane = None
        if self.unit_x == self.unit_y:
            plane = math.hypot(dx * self.scale_x, dy * self.scale_y), self.unit_x
        elif self.unit_x in METERS and self.unit_y in METERS:
            ratio = METERS[self.unit_y] / METERS[self.unit_x]
            plane = math.hypot(dx * self.scale_x, dy * self.scale_y * ratio), self.unit_x
        total = real and (math.hypot(dx * real[0], dy * real[1], real[2][0]), real[3])
        return {
            'x': (dx * self.scale_x, self.unit_x),
            'y': (dy * self.scale_y, self.unit_y),
            'z': (dz * self.z_step, self.height_unit),
            'plane': plane,
            'total': total or (plane if abs(dz) < SAME_PLANE else None),
        }
