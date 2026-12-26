"""Tratamentos aplicados a todas as fotos de uma pasta. Nenhum deles usa a interface."""
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

import photos
from photos import VALID_EXTENSIONS, for_each, is_gray, list_photos, stack_bits, to_uint8  # noqa: F401


def process_stack(stack_dir, operation, skip=None, progress=None):
    """
    Troca cada foto da pasta por operation(img). Retorna quantas foram trocadas.

    A imagem chega com os canais e a profundidade de bits que já tem: uma em escala de
    cinza continua com 1 canal, e uma de 16 bits, com 16.

    Args:
        operation: recebe a imagem e devolve a nova, sem alterar a original, ou None para
            não trocar
        skip: nome de um arquivo que não deve ser alterado
        progress: função(feitas, total)
    """
    def process(path):
        result = operation(photos.read(path))
        if result is None:
            return False
        photos.write(path, result)
        return True

    return sum(for_each([f for f in list_photos(stack_dir) if f.name != skip], process, progress))


def convert_to_8_bits(stack_dir, progress=None):
    """Reduz a 8 bits as fotos de 10 a 16, com a mesma escala em todas, para não escurecer nem piscar."""
    files = list_photos(stack_dir)
    bits = stack_bits(files) if files else 8
    process_stack(stack_dir, lambda img: None if img.dtype == np.uint8 else to_uint8(img, bits), progress=progress)


### Método de Operador Reinhard

def get_color_stats(img):
    """Média e desvio padrão de cada canal: LAB nas coloridas, o próprio cinza nas demais."""
    if img.ndim == 3:
        img = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)
    mean, std = cv2.meanStdDev(img)
    return mean.ravel(), std.ravel()

def inside(img, box):
    """A parte da foto dentro de box (x, y, largura, altura). A foto toda, se box é None ou fica fora dela."""
    if box is None:
        return img
    x, y, w, h = box
    part = img[y:y + h, x:x + w]
    return part if part.size else img

def transfer_color_stats(source_stats, target_img, box=None):
    """
    Ajusta média e desvio padrão de target_img para source_stats, obtido com
    get_color_stats(referência). As duas precisam ter o mesmo número de canais.
    box: a média e o desvio de target_img são medidos só nesta região.

    O ajuste depende só do valor do pixel, então é calculado uma vez para os 256
    valores possíveis de cada canal e aplicado como tabela.
    """
    is_color = target_img.ndim == 3
    target = cv2.cvtColor(target_img, cv2.COLOR_BGR2LAB) if is_color else target_img
    mean_s, std_s = source_stats
    mean_t, std_t = cv2.meanStdDev(inside(target, box))

    eps = 1e-5
    values = np.arange(256)[:, None]
    table = (values - mean_t.ravel()) * (std_s / (std_t.ravel() + eps)) + mean_s
    table = np.clip(table, 0, 255).astype("uint8").reshape(256, 1, len(mean_s))

    result = cv2.LUT(target, table)
    return cv2.cvtColor(result, cv2.COLOR_LAB2BGR) if is_color else result
    
def run_stack_equalization(stack_path, reference_image_path, progress=None, box=None):
    """
    Deixa média e contraste de todas as fotos da pasta iguais aos da referência.
    O cálculo é feito em 8 bits: um stack de 12 ou 16 é convertido antes.
    box: região (x, y, largura, altura) que conta no cálculo. O ajuste vale para a foto toda.
    """
    ref_path = Path(reference_image_path)
    convert_to_8_bits(stack_path)
    ref_img = inside(to_uint8(photos.read(ref_path)), box)
    color, gray = ((ref_img, cv2.cvtColor(ref_img, cv2.COLOR_BGR2GRAY)) if ref_img.ndim == 3
                   else (cv2.cvtColor(ref_img, cv2.COLOR_GRAY2BGR), ref_img))

    # Cada imagem é comparada com a referência no mesmo formato que ela (cor ou cinza)
    ref_stats = {3: get_color_stats(color), 2: get_color_stats(gray)}
    count = process_stack(stack_path, lambda img: transfer_color_stats(ref_stats[img.ndim], img, box),
                          skip=ref_path.name, progress=progress)
    print(f"Equalização concluída: {count} imagens processadas.")

def apply_downsampling(stack_dir, factor, progress=None):
    """
    Redimensiona todas as imagens da pasta.
    factor: 0.5 (50%), 0.25 (25%), etc.
    """
    def downsample(img):
        dim = tuple(max(1, int(side * factor)) for side in img.shape[1::-1])
        # INTER_AREA é o melhor algoritmo para redução de tamanho (evita moiré)
        return cv2.resize(img, dim, interpolation=cv2.INTER_AREA)

    return process_stack(stack_dir, downsample, progress=progress)

def apply_blur(stack_dir, kernel_size, progress=None):
    """
    Aplica filtro de mediana para remover ruído (salt & pepper).
    kernel_size: Deve ser ímpar (3, 5, 7...)
    """
    if kernel_size % 2 == 0:
        kernel_size += 1 # Garante que seja ímpar
    if kernel_size > 5:
        convert_to_8_bits(stack_dir)    # O OpenCV só faz medianas maiores que 5 em 8 bits

    return process_stack(stack_dir, lambda img: cv2.medianBlur(img, kernel_size), progress=progress)

def apply_crop(stack_dir, x, y, w, h, progress=None):
    """
    Recorta todas as imagens da pasta na mesma região.
    Imagens em que a região fica toda fora são mantidas como estão.
    """
    def crop(img):
        cropped = img[y:y + h, x:x + w]
        return cropped if cropped.size > 0 else None

    return process_stack(stack_dir, crop, progress=progress)

def cut_photos(source_dir, target_dir, box, progress=None):
    """
    Grava em target_dir as fotos de source_dir recortadas em box (x, y, largura, altura).
    As de source_dir não mudam. Foto em que a região fica toda fora vai inteira.
    """
    x, y, w, h = box

    def cut(path):
        img = photos.read(path)
        cropped = img[y:y + h, x:x + w]
        photos.write(Path(target_dir) / path.name, cropped if cropped.size > 0 else img)
        return True

    return sum(for_each(list_photos(source_dir), cut, progress))

def apply_inversion(stack_dir, progress=None):
    """
    Inverte as cores de todas as imagens (Negativo).
    Útil para transformar fundo branco em fundo preto (transparente no 3D).
    """
    files = list_photos(stack_dir)
    # Em 12 bits, o branco é 4095, e não o maior valor do arquivo de 16
    white = 2 ** stack_bits(files) - 1 if files else 255
    return process_stack(stack_dir, lambda img: cv2.bitwise_not(img) if img.dtype == np.uint8
                         else cv2.subtract(np.full_like(img, white), img), progress=progress)

def describe_stack(files):
    """Resumo das fotos, lido da primeira: (largura, altura, canais, bits, MB na memória)."""
    shape, dtype = photos.info(files[0])
    channels = shape[2] if len(shape) == 3 else 1
    megabytes = np.prod(shape, dtype=float) * dtype.itemsize * len(files) / 2 ** 20
    return shape[1], shape[0], channels, dtype.itemsize * 8, megabytes

def is_readable(file):
    """False se o arquivo está danificado ou não é uma imagem, apesar da extensão."""
    try:
        with Image.open(file):
            return True
    except (OSError, ValueError):
        return False

def is_grayscale(files):
    """True se todas as fotos têm 1 canal."""
    return all(is_gray(file) for file in files)

def apply_grayscale(stack_dir, progress=None):
    """
    Converte todas as imagens para Escala de Cinza (1 canal).
    Reduz o tamanho em memória por 3.
    """
    return process_stack(stack_dir, lambda img: cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else None,
                         progress=progress)

def generate_gif(stack_dir, output_path, duration_ms=100):
    """
    Gera um GIF animado a partir das imagens na pasta.
    duration: tempo entre frames em milissegundos.
    """
    files = list_photos(stack_dir)
    if not files:
        print("Nenhuma imagem encontrada na pasta para gerar o GIF.")
        return False

    bits = stack_bits(files)
    images = []
    for file in files:
        img = to_uint8(photos.read(file), bits)
        images.append(Image.fromarray(img if img.ndim == 2 else cv2.cvtColor(img, cv2.COLOR_BGR2RGB)))
    images[0].save(output_path, format="GIF", save_all=True, append_images=images[1:],
                   duration=duration_ms, loop=0)
    print(f"GIF salvo em: {output_path}")
    return True
