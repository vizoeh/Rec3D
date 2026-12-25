import cv2
import numpy as np
from pathlib import Path
from PIL import Image
from concurrent.futures import ThreadPoolExecutor

VALID_EXTENSIONS = {".png", ".jpg", ".jpeg", ".bmp", ".tif"}

def process_stack(stack_dir, operation, read_flag=cv2.IMREAD_COLOR, skip=None):
    """
    Aplica operation(img) a cada imagem da pasta e sobrescreve o arquivo.
    Retorna quantas imagens foram gravadas.

    Usa threads: quase todo o tempo é leitura e gravação de PNG no OpenCV, que
    libera o Python enquanto trabalha.

    Args:
        operation: recebe a imagem e devolve a nova, ou None para não gravar
        skip: nome de um arquivo que não deve ser alterado
    """
    files = sorted(f for f in Path(stack_dir).iterdir()
                   if f.suffix.lower() in VALID_EXTENSIONS and f.name != skip)

    def process(file_path):
        img = cv2.imread(str(file_path), read_flag)
        result = operation(img) if img is not None else None
        return result is not None and cv2.imwrite(str(file_path), result)

    with ThreadPoolExecutor(max_workers=4) as pool:
        return sum(pool.map(process, files))

### Método de Operador Reinhard

def get_dim(image_path):
    """
    Usa PIL para ler apenas o cabeçalho da imagem (rápido).
    Retorna: (width, height)
    """
    try:
        # O Image.open é "preguiçoso", não carrega a imagem na RAM
        with Image.open(str(image_path)) as img:
            return img.size # Retorna tupla (width, height)
    except Exception as e:
        print(f"Erro ao ler dimensões PIL: {e}")
        return 0, 0

def get_color_stats(img):
    """Média e desvio padrão de cada canal no espaço LAB."""
    mean, std = cv2.meanStdDev(cv2.cvtColor(img, cv2.COLOR_BGR2LAB))
    return mean.ravel(), std.ravel()

def transfer_color_stats(source_stats, target_img):
    """
    Ajusta média e desvio padrão LAB de target_img para source_stats, obtido
    com get_color_stats(referência).

    O ajuste depende só do valor do pixel, então é calculado uma vez para os 256
    valores possíveis de cada canal e aplicado como tabela.
    """
    tgt_lab = cv2.cvtColor(target_img, cv2.COLOR_BGR2LAB)
    mean_s, std_s = source_stats
    mean_t, std_t = cv2.meanStdDev(tgt_lab)

    eps = 1e-5
    values = np.arange(256)[:, None]
    table = (values - mean_t.ravel()) * (std_s / (std_t.ravel() + eps)) + mean_s
    table = np.clip(table, 0, 255).astype("uint8").reshape(256, 1, 3)

    return cv2.cvtColor(cv2.LUT(tgt_lab, table), cv2.COLOR_LAB2BGR)
    
def run_stack_equalization(stack_path, reference_image_path):
    """
    Processa todas as imagens na pasta stack_path usando a referência.
    Sobrescreve as imagens existentes na pasta Rec3D (já que são cópias).
    """
    ref_path = Path(reference_image_path)
    
    ### Carrega a imagem de referência
    ref_img = cv2.imread(str(ref_path))
    
    if ref_img is None:
        raise ValueError(f"Não foi possível ler a referência: {ref_path}")

    ref_stats = get_color_stats(ref_img)
    count = process_stack(stack_path, lambda img: transfer_color_stats(ref_stats, img),
                          skip=ref_path.name)
            
    print(f"Equalização concluída: {count} imagens processadas.")

def apply_downsampling(stack_dir, factor):
    """
    Redimensiona todas as imagens da pasta.
    factor: 0.5 (50%), 0.25 (25%), etc.
    """
    def downsample(img):
        dim = (int(img.shape[1] * factor), int(img.shape[0] * factor))
        # INTER_AREA é o melhor algoritmo para redução de tamanho (evita moiré)
        return cv2.resize(img, dim, interpolation=cv2.INTER_AREA)

    return process_stack(stack_dir, downsample)

def apply_blur(stack_dir, kernel_size):

    """
    Aplica filtro de mediana para remover ruído (salt & pepper).
    kernel_size: Deve ser ímpar (3, 5, 7...)
    """
    if kernel_size % 2 == 0:
        kernel_size += 1 # Garante que seja ímpar

    return process_stack(stack_dir, lambda img: cv2.medianBlur(img, kernel_size))

def apply_crop(stack_dir, x, y, w, h):
    """
    Recorta todas as imagens da pasta na mesma região.
    Imagens em que a região fica toda fora são mantidas como estão.
    """
    def crop(img):
        cropped = img[y:y + h, x:x + w]
        return cropped if cropped.size > 0 else None

    return process_stack(stack_dir, crop, cv2.IMREAD_UNCHANGED)

def apply_inversion(stack_dir):
    """
    Inverte as cores de todas as imagens (Negativo).
    Útil para transformar fundo branco em fundo preto (transparente no 3D).
    """
    # bitwise_not funciona para uint8 e uint16
    return process_stack(stack_dir, cv2.bitwise_not, cv2.IMREAD_UNCHANGED)

def get_statistics(stack_dir):
    """
    Retorna estatísticas básicas (média, desvio padrão) das imagens na pasta.
    """
    folder = Path(stack_dir)
    valid_extensions = {".png", ".jpg", ".jpeg", ".bmp", ".tif"}
    files = sorted([f for f in folder.iterdir() if f.suffix.lower() in valid_extensions])
    
    files= sorted(f for f in folder.iterdir() if f.suffix.lower() in valid_extensions)
    num_images = len(files)

    if num_images == 0:
        return None
    
    # Tamanho em Disco
    total_size_bt = sum(f.stat().st_size for f in files)
    total_size_kb = total_size_bt / (1024)
    total_size_mb = total_size_bt / (1024*1024)

    # Metadados de Imagem
    sample_img = cv2.imread(str(files[0]), cv2.IMREAD_UNCHANGED)
    height, width = sample_img.shape[:2] # Altura e Largura    
    channels = 1 if len(sample_img.shape) == 2 else sample_img.shape[2] # Canais de cor

    # Bit depth (dtype)
    dtype = sample_img.dtype
    if dtype == "uint8":
        bytes = 1
        bit_depth = "8-bit"
    elif dtype == "uint16":
        bytes = 2
        bit_depth = "16-bit"
    else:
        bytes = 4
        bit_depth = str(dtype)

    # Memória estimada
    # W * H * Canais * Bytes  * Número de imagens 
    raw_ram_bytes = width * height * channels * bytes * num_images
    raw_ram_mb = raw_ram_bytes / (1024 * 1024)

    # Voxel
    total_voxels = width * height * num_images

    # Formatando em HTML
    info_text = (
        f"<b>GEOMETRIA</b><br>"
        f"  Dimensões: {width} x {height} px<br>"
        f"  Fatias (Z): {num_images} imagens<br>"
        f"  Total Estimado de Voxels (1px/img)s: {total_voxels:,} vx<br><br>" # A vírgula formata milhar (1,000,000)
        
        f"<b>ARQUIVO</b><br>"
        f"  Disco Total: {total_size_mb:.2f} MB<br>"
        f"  Espaço por Imagem: {(total_size_kb/num_images):.2f} KB<br>"
        f"  Canais de cor: {channels}<br>"
        f"  Profundidade: {bit_depth}<br><br>"
        
        f"<b>PERFORMANCE</b><br>"
        f" RAM Estimada: <span style='color:blue'>{raw_ram_mb:.2f} MB</span><br>"
        f"<i>(Tamanho descomprimido na memória)</i>"
    )
    return info_text
    
def apply_grayscale(stack_dir):
    """
    Converte todas as imagens para Escala de Cinza (1 canal).
    Reduz o tamanho em memória por 3.
    """
    return process_stack(stack_dir, lambda img: cv2.cvtColor(img, cv2.COLOR_BGR2GRAY))

def generate_gif(stack_dir, output_path, duration_ms=100):
    """
    Gera um GIF animado a partir das imagens na pasta.
    duration: tempo entre frames em milissegundos.
    """
    folder = Path(stack_dir)
    valid_extensions = {".png", ".jpg", ".jpeg", ".bmp", ".tif"}
    files = sorted([f for f in folder.iterdir() if f.suffix.lower() in valid_extensions])
    
    if not files:
        print("Nenhuma imagem encontrada na pasta para gerar o GIF.")
        return False

    images = []
    for file_path in files:
        img = Image.open(file_path)
        images.append(img)

    if images:
        images[0].save(
            output_path,
            format="GIF",
            save_all=True,
            append_images=images[1:],
            duration=duration_ms,
            loop=0
        )
        print(f"GIF salvo em: {output_path}")
    else:
        return False
    return True