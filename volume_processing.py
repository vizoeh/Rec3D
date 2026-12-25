import numpy as np
from PIL import Image
from pathlib import Path
from scipy.interpolate import make_interp_spline

def to_uint8(stack):
    """
    Converte o stack para 8 bits com uma única escala para todas as camadas.

    Imagens de 10 a 16 bits são reduzidas pela menor profundidade de bits que
    contém o maior valor do stack (câmeras de 12 bits salvam em arquivos de 16).
    """
    if stack.dtype == np.uint8:
        return stack
    if stack.dtype == bool:
        return stack.astype(np.uint8) * 255

    peak = stack.max()
    if np.issubdtype(stack.dtype, np.integer) and stack.min() >= 0:
        bits = next(b for b in (8, 10, 12, 14, 16, 32, 64) if peak < 2 ** b)
        return (stack >> (bits - 8)).astype(np.uint8)

    # Ponto flutuante: usa a faixa de valores do próprio stack
    low = stack.min()
    return ((stack - low) * (255 / max(peak - low, 1e-12))).round().astype(np.uint8)

# VERSÃO RESUMIDA
class VolumeManager:
    def __init__(self):
        self.volume = None
        self.z_thicknesses = None

        self.dims = (0, 0, 0)
        self.is_grayscale = False
        
        self.z_thicknesses = None 
        self.z_starts = None
        self.z_cumulative = None 
        self.total_z_height = 0

        self.interpolation_mode = 'none'  # Modo padrão

    def load_stack(self, folder):
        valid_exts = {".png", ".jpg", ".jpeg", ".bmp", ".tif"}


        path = Path(folder)
        files = sorted([f for f in path.iterdir() if f.suffix.lower() in valid_exts])

        if not files: return False

        # Carrega tudo em uma linha usando list comprehension
        temp_imgs = []
        for f in files:
            img = Image.open(f)
            if img.mode == 'P': # Paleta: o pixel guarda um índice, não a cor
                img = img.convert('RGB')
            # transformamos em array imediatamente para não manter objeto PIL aberto
            temp_imgs.append(np.array(img)) 
            
        # Empilha tudo num array NumPy 3D ou 4D
        try:
            self.volume = to_uint8(np.stack(temp_imgs))
        except ValueError:
            print("Erro: As imagens possuem tamanhos diferentes!")
            return False
        
        shape = self.volume.shape # (D, H, W, C)

        if len(shape) == 3:
            # (Depth, Height, Width) -> Grayscale
            self.dims = shape
            self.is_grayscale = True
        elif len(shape) == 4:
            # (Depth, Height, Width, Channels) -> RGB
            self.dims = shape[:3] # Ignora o canal de cor na tupla de dimensões
            self.is_grayscale = False
        
        self.z_thicknesses = np.ones(self.dims[0], dtype=int)
        self.z_starts = np.arange(self.dims[0], dtype=int)
        self.update_geometry()
        
        print(f"Volume carregado. Shape: {self.volume.shape}. Grayscale: {self.is_grayscale}")
        return True
    
    def update_geometry(self):
        """Recalcula a altura física total e a régua de posições"""
        self.total_z_height = np.sum(self.z_thicknesses)
        
        # Cria a 'régua' acumulada.
        # Ex: [10, 20] -> [10, 30]. O pixel 15 cai no indice 1 (menor que 30, maior que 10)
        self.z_cumulative = np.cumsum(self.z_thicknesses)

    def set_layer_data(self, data):
        if self.volume is None: 
            return

        d = self.dims[0]
        count = min(len(data), d)
        
        # Extrai starts e sizes
        new_starts = [int(item[0]) for item in data[:count]]
        new_thicks = [int(item[1]) for item in data[:count]]
        
        # Completa se necessário
        if count < d:
            diff = d - count
            last_end = new_starts[-1] + new_thicks[-1] if count > 0 else 0
            for i in range(diff):
                new_starts.append(last_end + i)
                new_thicks.append(1)
        
        # Armazena AMBOS
        self.z_starts = np.array(new_starts, dtype=int)
        self.z_thicknesses = np.array(new_thicks, dtype=int)
        
        self.update_geometry()

    def get_layer_at(self, z):
        """Retorna a imagem da camada que ocupa o pixel z."""
        idx = np.searchsorted(self.z_cumulative, z, side='right')
        return self.volume[min(idx, self.dims[0] - 1)]

    def get_slice_texture(self, axis, pct):
        """
        Retorna fatia 2D do volume com interpolação opcional.
        
        Args:
            axis: 'x', 'y' ou 'z'
            pct: Percentual da posição (0-100)
        
        Returns:
            Array 2D (grayscale) ou 3D (RGB) da fatia
        """
        d, h, w = self.dims[:3]
        
        # ─────────────────────────────────────────────────────────────
        # EIXO Z (Topo) - Sem interpolação necessária
        # ─────────────────────────────────────────────────────────────
        if axis == 'z':
            target_pixel_z = int((pct/100) * self.total_z_height - 1)
            idx = np.searchsorted(self.z_cumulative, target_pixel_z, side='right')
            idx = min(idx, d-1)
            return self.volume[idx, :, :]
        
        # ─────────────────────────────────────────────────────────────
        # EIXOS LATERAIS (X ou Y) - Aplicar interpolação
        # ─────────────────────────────────────────────────────────────
        
        # Extrai fatia lateral
        if axis == 'x':
            idx = int(pct/100 * (w-1))
            if self.is_grayscale:
                raw = self.volume[:, :, idx]
            else:
                raw = self.volume[:, :, idx, :]
        else:  # axis == 'y'
            idx = int(pct/100 * (h-1))
            if self.is_grayscale:
                raw = self.volume[:, idx, :]
            else:
                raw = self.volume[:, idx, :, :]
        
        # ─────────────────────────────────────────────────────────────
        # Aplica interpolação baseada no modo selecionado
        # ─────────────────────────────────────────────────────────────
        
        if self.interpolation_mode == 'none':
            # Original: repete cada camada por sua espessura
            return np.repeat(raw, self.z_thicknesses, axis=0)
        
        elif self.interpolation_mode == 'adaptive':
            # Linear entre os centros das camadas, com as espessuras reais
            return self._interpolate_adaptive(raw)
        
        elif self.interpolation_mode == 'cubic':
            # Mais suave: interpolação cúbica
            return self._interpolate_cubic(raw)
        
        else:
            # Fallback para 'none' se modo inválido
            return np.repeat(raw, self.z_thicknesses, axis=0)


    # ─────────────────────────────────────────────────────────────────
    # MÉTODO AUXILIAR 1: Seletor de modo de interpolação
    # ─────────────────────────────────────────────────────────────────

    def set_interpolation(self, mode):
        """
        Define o modo de interpolação para fatias laterais.
        
        Args:
            mode (str): Modo de interpolação
                - 'none': Sem interpolação (np.repeat)
                - 'adaptive': Linear entre os centros das camadas - RECOMENDADO
                - 'cubic': Spline cúbica - MAIS SUAVE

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
            'adaptive': '⭐ Linear (recomendado)',
            'cubic': '🎨 Cúbico (mais suave)'
        }
        
        print(f"✓ Interpolação: {descriptions.get(mode, mode)}")


    # ─────────────────────────────────────────────────────────────────
    # MÉTODOS AUXILIARES 2: Interpolação em Z
    # ─────────────────────────────────────────────────────────────────

    def _z_positions(self):
        """Centros das camadas e dos pixels de saída, na mesma régua."""
        centers = self.z_cumulative - self.z_thicknesses / 2.0
        pixels = np.arange(self.total_z_height) + 0.5
        return centers, pixels

    def _interpolate_adaptive(self, raw):
        """
        Interpolação linear entre os centros das duas camadas vizinhas.

        Args:
            raw: fatia lateral (camadas, pixels) ou (camadas, pixels, canais)

        Returns:
            Array interpolado com altura = total_z_height
        """
        if len(raw) == 1:
            return np.repeat(raw, self.z_thicknesses, axis=0)

        centers, pixels = self._z_positions()
        before = np.clip(np.searchsorted(centers, pixels) - 1, 0, len(raw) - 2)
        weight = (pixels - centers[before]) / (centers[before + 1] - centers[before])
        # Antes do primeiro centro e depois do último, mantém a camada da ponta
        weight = np.clip(weight, 0, 1).astype(np.float32)
        weight = weight.reshape(-1, *[1] * (raw.ndim - 1))

        layers = raw.astype(np.float32)
        result = layers[before] * (1 - weight) + layers[before + 1] * weight
        return np.rint(result).astype(np.uint8)

    def _interpolate_cubic(self, raw):
        """
        Interpolação por spline cúbica: uma única spline para todos os pixels.
        Com menos de 4 camadas não há spline cúbica, então usa a linear.
        """
        if len(raw) < 4:
            return self._interpolate_adaptive(raw)

        centers, pixels = self._z_positions()
        result = make_interp_spline(centers, raw.astype(float), k=3)(pixels)
        return np.rint(np.clip(result, 0, 255)).astype(np.uint8)
