"""
Materiais inventados com resultado exato, para conferir as medições do Rec3D.

Uma forma é uma função dentro(x, y, z) com o volume dado por fórmula. Uma foto é o corte
dela em uma altura, sem espessura, como em uma amostra lixada.
"""
from dataclasses import dataclass
from typing import Callable

import cv2
import numpy as np

LIGHT, DARK = 200, 20


@dataclass
class Shape:
    inside: Callable        # (x, y, z) -> bool, com arrays
    volume: float           # Exato, por fórmula
    height: float           # Extensão em z, a partir de 0
    side: float             # Lado da foto


def sphere(r=20, side=60):
    c = side / 2
    return Shape(lambda x, y, z: (x - c) ** 2 + (y - c) ** 2 + (z - c) ** 2 < r * r, 4 / 3 * np.pi * r ** 3, side, side)


def ellipsoid(a=26, b=12, c=16, angle=35, side=70):
    """Inclinado em torno de y e girado no plano da foto: nenhum eixo coincide com os da foto."""
    t = np.radians(angle)
    m, cos, sin = side / 2, np.cos(t), np.sin(t)

    def inside(x, y, z):
        x, y, z = x - m, y - m, z - m
        x, y = x * cos - y * sin, x * sin + y * cos
        x, z = x * cos - z * sin, x * sin + z * cos
        return (x / a) ** 2 + (y / b) ** 2 + (z / c) ** 2 < 1
    return Shape(inside, 4 / 3 * np.pi * a * b * c, side, side)


def torus(ring=18, tube=7, side=60):
    """Em pé: quase todas as fotos cortam o anel em dois pedaços."""
    c = side / 2
    return Shape(lambda x, y, z: (np.hypot(x - c, z - c) - ring) ** 2 + (y - c) ** 2 < tube ** 2,
                 2 * np.pi ** 2 * ring * tube ** 2, side, side)


def tilted_cylinder(r=8, length=40, angle=40, side=70):
    c, t = side / 2, np.radians(angle)

    def inside(x, y, z):
        x, y, z = x - c, y - c, z - c
        along = z * np.cos(t) + x * np.sin(t)
        across = x * np.cos(t) - z * np.sin(t)
        return (np.abs(along) < length / 2) & (across ** 2 + y ** 2 < r * r)
    return Shape(inside, np.pi * r * r * length, side, side)


def cone(r=20, h=40, side=50):
    """Assimétrico em z: o caso em que atribuir a camada ao lado errado aparece mais."""
    c = side / 2
    return Shape(lambda x, y, z: (z > 5) & (z < 5 + h) & (np.hypot(x - c, y - c) < r * (1 - (z - 5) / h)),
                 np.pi * r * r * h / 3, side, side)


SHAPES = {'esfera': sphere, 'elipsoide inclinado': ellipsoid, 'anel (toro)': torus,
          'cilindro inclinado': tilted_cylinder, 'cone': cone}


def photographs(shape, positions, pixel=0.25):
    """Uma foto em cada altura de `positions`: escuro dentro da forma."""
    n = round(shape.side / pixel)
    y, x = (np.mgrid[:n, :n] + 0.5) * pixel
    return np.stack([np.where(shape.inside(x, y, z), DARK, LIGHT) for z in positions]).astype(np.uint8)


def irregular_positions(height, count, rng, spread=0.6):
    """Alturas de 0 a height com passos desiguais, como um polimento manual. spread=0: passos iguais."""
    steps = 1 + spread * rng.uniform(-1, 1, count - 1)
    return np.concatenate([[0], np.cumsum(steps)]) * height / steps.sum()


def boolean_spheres(rng, porosity, radius, size, positions, clusters=None):
    """
    Material com esferas em posições ao acaso, que podem se sobrepor (modelo booleano).

    A porosidade do material inteiro é exata: 1 - exp(-densidade x volume médio da esfera).
    A de uma amostra dele varia em torno desse valor, e é isso que o intervalo de 95% deve cobrir.

    Args:
        radius: raio, ou função(rng, n) que sorteia n raios
        size: lado da foto em px; 1 px = 1 unidade
        clusters: (esferas por grupo, raio do grupo) para juntar as esferas em grupos
    """
    pick = radius if callable(radius) else lambda rng, n: np.full(n, float(radius))
    sample = pick(np.random.default_rng(0), 100_000)
    density = -np.log(1 - porosity) / (4 / 3 * np.pi * np.mean(sample ** 3))
    margin = float(sample.max()) + (3 * clusters[1] if clusters else 0)
    low = np.array([-margin, -margin, positions[0] - margin])
    span = np.array([size + 2 * margin, size + 2 * margin, positions[-1] - positions[0] + 2 * margin])
    per_group = clusters[0] if clusters else 1
    count = rng.poisson(density / per_group * span.prod())
    centres = low + rng.random((count, 3)) * span
    if clusters:
        # Esferas do mesmo grupo se sobrepõem mais: a porosidade real fica abaixo de `porosity`, sem
        # fórmula. Quem usa grupos deve estimá-la pela média de muitas amostras.
        centres = np.repeat(centres, rng.poisson(per_group, count), axis=0)
        centres = centres + rng.normal(0, clusters[1], centres.shape)
    radii = pick(rng, len(centres))
    volume = np.full((len(positions), size, size), LIGHT, np.uint8)
    for (cx, cy, cz), r in zip(centres, radii):
        for k in np.flatnonzero(np.abs(positions - cz) < r):
            reach = np.sqrt(r * r - (positions[k] - cz) ** 2)
            x0, x1 = max(0, int(cx - reach)), min(size, int(cx + reach) + 2)
            y0, y1 = max(0, int(cy - reach)), min(size, int(cy + reach) + 2)
            if x0 < x1 and y0 < y1:
                y, x = np.ogrid[y0:y1, x0:x1]
                volume[k, y0:y1, x0:x1][(x + .5 - cx) ** 2 + (y + .5 - cy) ** 2 < reach * reach] = DARK
    return volume


def camera(volume, blur=1.0, noise=8.0, seed=0):
    """O que a câmera acrescenta: borda desfocada e ruído."""
    rng = np.random.default_rng(seed)
    result = [cv2.GaussianBlur(p.astype(np.float32), (0, 0), blur) if blur else p.astype(np.float32) for p in volume]
    return np.clip(np.stack(result) + rng.normal(0, noise, volume.shape), 0, 255).round().astype(np.uint8)
