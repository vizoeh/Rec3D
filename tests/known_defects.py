"""
Trincas e falta de fusão com volume exato, para conferir as medições do Rec3D.

São os defeitos mais difíceis de medir: finos, achatados e irregulares. O volume continua exato
porque ondular uma lâmina, deslocando cada ponto dela ao longo da espessura, não muda o volume.
"""
from dataclasses import dataclass, field

import numpy as np

from known_shapes import DARK, LIGHT


@dataclass
class Defect:
    centre: np.ndarray          # (x, y, z)
    axes: np.ndarray            # Linhas u, v, n: as duas direções da lâmina e a da espessura
    size: tuple                 # Meia largura em u e em v
    thickness: float            # A maior espessura
    lobes: list = field(default_factory=list)   # [(ondas, amplitude, fase)] do contorno
    wave: tuple = (0, 1, 0, 0)  # Amplitude, comprimento de onda e fases da ondulação
    flat: bool = True           # Espessura constante (trinca) ou que some na borda (falta de fusão)

    @property
    def volume(self):
        area = np.pi * self.size[0] * self.size[1] * (1 + sum(a * a for _, a, _ in self.lobes) / 2)
        return area * self.thickness * (1 if self.flat else 2 / 3)

    @property
    def reach(self):
        """Meia extensão em x, y e z, com folga."""
        wide = 1 + sum(a for _, a, _ in self.lobes)
        half = np.array([self.size[0] * wide, self.size[1] * wide, self.thickness / 2 + self.wave[0]])
        return np.sqrt(((self.axes * half[:, None]) ** 2).sum(axis=0))

    def inside(self, x, y, z):
        d = x - self.centre[0], y - self.centre[1], z - self.centre[2]
        u, v, n = (sum(a * b for a, b in zip(axis, d)) for axis in self.axes)
        amplitude, length, phase_u, phase_v = self.wave
        if amplitude:
            n = n - amplitude / 2 * (np.sin(2 * np.pi * u / length + phase_u) + np.sin(2 * np.pi * v / length + phase_v))
        u, v = u / self.size[0], v / self.size[1]
        s = u * u + v * v
        if self.lobes:
            angle = np.arctan2(v, u)
            s = s / (1 + sum(a * np.cos(k * angle + p) for k, a, p in self.lobes)) ** 2
        half = self.thickness / 2 * (1 if self.flat else np.sqrt(np.clip(1 - s, 0, None)))
        return (s < 1) & (np.abs(n) < half)

    def draw(self, photo, z, scale=1, tone=DARK):
        """Escurece na foto o corte deste defeito na altura z. scale: pontos por unidade."""
        if abs(z - self.centre[2]) > self.reach[2]:
            return
        low = np.maximum(0, np.floor((self.centre[:2] - self.reach[:2]) * scale)).astype(int)
        high = np.minimum(photo.shape[::-1], np.ceil((self.centre[:2] + self.reach[:2]) * scale)).astype(int)
        if (low < high).all():
            y, x = np.ogrid[low[1]:high[1], low[0]:high[0]]
            photo[low[1]:high[1], low[0]:high[0]][self.inside((x + .5) / scale, (y + .5) / scale, z)] = tone


def plane_axes(tilt, turn=0.0):
    """
    Direções de uma lâmina. tilt: ângulo com o plano das fotos, em graus (0 = deitada, 90 = em pé);
    turn: giro no plano da foto.
    """
    t, a = np.radians([tilt, turn])
    u = np.array([np.cos(a), np.sin(a), 0])
    side = np.array([-np.sin(a), np.cos(a), 0])
    up = np.array([0, 0, 1.0])
    v = np.cos(t) * side + np.sin(t) * up
    return np.stack([u, v, np.cross(u, v)])


def crack(rng, opening, tilt, radius=60, centre=(0, 0, 0)):
    """Disco fino e ondulado, com a mesma abertura em toda parte."""
    return Defect(np.array(centre, float), plane_axes(tilt, rng.uniform(0, 180)), (radius, radius), opening,
                  wave=(radius / 10, radius * 1.3, *rng.uniform(0, 2 * np.pi, 2)))


def lack_of_fusion(rng, tilt, width=70, thickness=16, centre=(0, 0, 0)):
    """Vazio achatado e ondulado, com contorno em lóbulos e pontas que afinam. Sem pó solto dentro."""
    lobes = [(k, rng.uniform(.08, .22), rng.uniform(0, 2 * np.pi)) for k in (2, 3, 5)]
    return Defect(np.array(centre, float), plane_axes(tilt, rng.uniform(0, 180)), (width, width * rng.uniform(.4, .7)), thickness,
                  lobes, (thickness / 3, width * 1.2, *rng.uniform(0, 2 * np.pi, 2)), flat=False)


def draw_layers(defects, positions, shape, scale=1):
    """Uma foto (altura, largura) em cada altura de positions, com o fundo claro."""
    volume = np.full((len(positions), *shape), LIGHT, np.uint8)
    for photo, z in zip(volume, positions):
        for defect in defects:
            defect.draw(photo, z, scale)
    return volume
