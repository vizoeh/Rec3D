import cv2
import numpy as np
from scipy.interpolate import PchipInterpolator

import photos
from photos import to_uint8

MIN_ROWS, MAX_ROWS = 256, 1024      # Linhas das texturas laterais


class VolumeManager:
    """
    As fotos empilhadas e a posição de cada uma em Z.

    As espessuras são guardadas em px do volume, sem arredondar: medidas, frações e malhas
    usam o valor exato. Só o desenho das faces laterais é uma amostra, com número fixo de linhas.
    """
    def __init__(self):
        self.volume = None
        self._negative = None               # Cópia com os tons invertidos, só enquanto é usada
        self.dims = (0, 0, 0)
        self.is_grayscale = False
        self.revision = 0                   # Muda a cada carga de fotos ou de espessuras

        self.z_thicknesses = np.zeros(0)    # Espessura de cada camada
        self.z_starts = np.zeros(0)         # Onde cada camada começa
        self.z_cumulative = np.zeros(0)     # Onde cada camada termina
        self.total_z_height = 0.0

        self.interpolation_mode = 'none'    # Modo padrão

    @property
    def z_edges(self):
        """Fronteiras das camadas em px, começando em 0: uma a mais que o número de camadas."""
        return np.concatenate([[0.0], self.z_cumulative])

    def negative(self):
        """O volume com os tons invertidos (255 - tom), calculado uma vez por carga das fotos."""
        if self._negative is None:
            result = np.empty_like(self.volume)
            photos.for_each(range(len(result)), lambda i: np.invert(self.volume[i], out=result[i]))
            self._negative = result
        return self._negative

    def release(self):
        """Libera a memória das fotos."""
        self.volume = self._negative = None

    def load_stack(self, folder, progress=None):
        """
        Lê as fotos da pasta. progress: função(feitas, total).
        Retorna False, sem mudar o volume atual, se não há fotos ou os tamanhos são diferentes.
        """
        files = photos.list_photos(folder)
        if not files:
            return False

        shape = photos.info(files[0])[0]
        bits = photos.stack_bits(files)
        color = [not photos.is_gray(f) for f in files]
        if any(photos.info(f)[0][:2] != shape[:2] for f in files) or any(color) != all(color):
            print("Erro: As imagens possuem tamanhos ou canais diferentes!")
            return False

        volume = np.empty((len(files), *shape), np.uint8)
        # Fotos em ponto flutuante precisam de uma escala comum, então são convertidas juntas
        floating = [] if photos.info(files[0])[1].kind != 'f' else np.stack([photos.read(f) for f in files])
        if len(floating):
            floating = to_uint8(floating)

        def load(i):
            image = floating[i] if len(floating) else to_uint8(photos.read(files[i]), bits)
            if image.ndim == 3:
                cv2.cvtColor(image, cv2.COLOR_BGR2RGB, dst=volume[i])
            else:
                volume[i] = image

        photos.for_each(range(len(files)), load, progress)
        self.volume, self._negative = volume, None
        self.dims = volume.shape[:3]
        self.is_grayscale = volume.ndim == 3
        self._set_thicknesses(np.ones(self.dims[0]))
        print(f"Volume carregado. Shape: {self.volume.shape}. Grayscale: {self.is_grayscale}")
        return True

    def _set_thicknesses(self, thicknesses):
        self.z_thicknesses = np.asarray(thicknesses, dtype=float)
        self.z_cumulative = np.cumsum(self.z_thicknesses)
        self.z_starts = self.z_edges[:-1]
        self.total_z_height = float(self.z_cumulative[-1])
        self.revision += 1

    def set_layer_data(self, data):
        """data: [(início, espessura), ...] em px. Camadas que faltarem ficam com 1 px."""
        if self.volume is None:
            return
        thicknesses = np.ones(self.dims[0])
        given = [size for _, size in data[:self.dims[0]]]
        thicknesses[:len(given)] = given
        self._set_thicknesses(thicknesses)

    def layer_index(self, z):
        """Número da camada que ocupa a posição z, em px. Camadas de espessura 0 nunca são achadas."""
        last = np.flatnonzero(self.z_thicknesses)[-1]
        return np.minimum(np.searchsorted(self.z_cumulative, z, side='right'), last)

    def get_layer_at(self, z):
        """Retorna a imagem da camada que ocupa a posição z, em px."""
        return self.volume[self.layer_index(z)]

    def sample_rows(self, z0, z1):
        """Linhas para desenhar de z0 a z1: 4 na camada mais fina, dentro dos limites."""
        thinnest = self.z_thicknesses[self.z_thicknesses > 0].min()
        return int(np.clip(np.ceil(4 * (z1 - z0) / thinnest), MIN_ROWS, MAX_ROWS))

    def get_side(self, axis, index, z0=0.0, z1=None, rows=None):
        """
        Corte lateral do volume, de z0 a z1, com a interpolação escolhida.

        Args:
            axis: 'x' ou 'y'
            index: coluna (x) ou linha (y) das fotos
            rows: número de linhas do resultado; se omitido, sample_rows()

        Returns:
            Array (linhas, px) ou (linhas, px, canais). As linhas são igualmente
            espaçadas, e cada uma mostra o valor no centro dela.
        """
        z1 = self.total_z_height if z1 is None else z1
        rows = rows or self.sample_rows(z0, z1)
        raw = self.volume[:, :, index] if axis == 'x' else self.volume[:, index]
        z = z0 + (np.arange(rows) + 0.5) * (z1 - z0) / rows
        if self.interpolation_mode == 'adaptive':
            return self._interpolate_adaptive(raw, z)
        if self.interpolation_mode == 'cubic':
            return self._interpolate_cubic(raw, z)
        return raw[self.layer_index(z)]

    # ─────────────────────────────────────────────────────────────────
    # MÉTODO AUXILIAR 1: Seletor de modo de interpolação
    # ─────────────────────────────────────────────────────────────────

    def set_interpolation(self, mode):
        """
        Define o modo de interpolação para fatias laterais.
        
        Args:
            mode (str): Modo de interpolação
                - 'none': Sem interpolação (cada px mostra a sua camada)
                - 'adaptive': Linear entre os centros das camadas
                - 'cubic': Cúbica monótona (PCHIP), sem mudança brusca nas fotos - RECOMENDADO

            Os dois modos de interpolação respeitam as espessuras irregulares.
        """
        valid_modes = ['none', 'adaptive', 'cubic']
        
        if mode not in valid_modes:
            print(f"⚠️  Modo '{mode}' inválido. Modos válidos: {valid_modes}")
            print("   Usando 'adaptive' (padrão)")
            mode = 'adaptive'
        
        self.interpolation_mode = mode
        
        # Feedback visual
        descriptions = {
            'none': '⚡ Sem interpolação (mais rápido)',
            'adaptive': 'Linear',
            'cubic': '⭐ Cúbica suave (recomendada)'
        }
        
        print(f"✓ Interpolação: {descriptions.get(mode, mode)}")


    # ─────────────────────────────────────────────────────────────────
    # MÉTODOS AUXILIARES 2: Interpolação em Z
    # ─────────────────────────────────────────────────────────────────

    def _centers(self, raw):
        """Centros e fotos das camadas que têm espessura: dois centros não podem coincidir."""
        real = self.z_thicknesses > 0
        return (self.z_cumulative - self.z_thicknesses / 2)[real], raw[real]

    def _interpolate_adaptive(self, raw, z):
        """
        Interpolação linear entre os centros das duas camadas vizinhas.

        Args:
            raw: fatia lateral (camadas, pixels) ou (camadas, pixels, canais)
            z: posição de cada linha do resultado
        """
        centers, raw = self._centers(raw)
        if len(raw) == 1:
            return np.repeat(raw, len(z), axis=0)

        before = np.clip(np.searchsorted(centers, z) - 1, 0, len(raw) - 2)
        weight = (z - centers[before]) / (centers[before + 1] - centers[before])
        # Antes do primeiro centro e depois do último, mantém a camada da ponta
        weight = np.clip(weight, 0, 1).astype(np.float32)
        weight = weight.reshape(-1, *[1] * (raw.ndim - 1))

        layers = raw.astype(np.float32)
        result = layers[before] * (1 - weight) + layers[before + 1] * weight
        return np.rint(result).astype(np.uint8)

    def _interpolate_cubic(self, raw, z):
        """
        Interpolação cúbica monótona (PCHIP): nunca sai da faixa de tons das duas fotos vizinhas.
        Uma spline cúbica comum cria tons que não existem nas fotos, sobretudo nas pontas.
        """
        centers, layers = self._centers(raw)
        if len(layers) == 1:
            return self._interpolate_adaptive(raw, z)

        # Antes do primeiro centro e depois do último, mantém a camada da ponta
        result = PchipInterpolator(centers, layers.astype(float))(np.clip(z, centers[0], centers[-1]))
        return np.rint(result).astype(np.uint8)
