import csv
import math
import numpy as np

def _read_text(filepath):
    """Texto do arquivo. O Excel em português pode salvar em UTF-8 ou na codificação do Windows."""
    with open(filepath, 'rb') as f:
        data = f.read()
    try:
        return data.decode('utf-8-sig')
    except UnicodeDecodeError:
        return data.decode('cp1252', errors='replace')

def load_csv_data(filepath):
    """ 
    Lê um CSV e retorna um dicionário {filename: value}.
    Ignora erros de formatação e foca em ler linhas com pelo menos 2 colunas.

    Aceita colunas separadas por vírgula, ponto e vírgula ou tabulação. Nos dois últimos
    casos, o número pode ter vírgula decimal, como o Excel em português salva.
    """
    data = {}
    try:
        text = _read_text(filepath)
        delimiter = next((d for d in ';\t' if d in text), ',')
        for row in csv.reader(text.splitlines(), delimiter=delimiter):
            # Precisa ter pelo menos Nome e Valor
            if len(row) >= 2:
                try:
                    # Tenta converter para float, se falhar ignora
                    value = float(row[1].strip().replace(',', '.'))
                except ValueError:
                    continue
                if math.isfinite(value):
                    data[row[0].strip()] = value
    except Exception as e:
        print(f"Erro ao ler CSV: {e}")
    return data

def save_csv_data(filepath, data_list, header=("Arquivo", "Valor")):
    """ 
    Salva uma lista de tuplas [(filename, value), ...] em um arquivo CSV.
    Colunas além das duas primeiras são ignoradas por load_csv_data.
    """
    try:
        with open(filepath, mode='w', newline='', encoding='utf-8') as f:
            writer = csv.writer(f)
            writer.writerow(header)
            writer.writerows(data_list)
        return True
    except Exception as e:
        print(f"Erro ao salvar CSV: {e}")
        return False

def thicknesses(positions, strategy, single=1.0):
    """
    Espessura de cada camada, na unidade das posições e sem arredondar.
    single: espessura usada quando só há uma foto.
    """
    pos = np.array(positions, dtype=float)
    n = len(pos)
    if n < 2:
        return np.full(n, float(single))

    steps = np.abs(np.diff(pos))
    if strategy == 'troughNext':
        return np.append(steps, steps[-1])      # A última repete a anterior
    if strategy == 'troughPrevious':
        return np.insert(steps, 0, steps[0])    # A primeira repete a seguinte
    if strategy == 'centerAvg':
        return np.concatenate([[steps[0] / 2], np.abs(pos[2:] - pos[:-2]) / 2, [steps[-1] / 2]])
    raise ValueError(f'Estratégia "{strategy}" desconhecida')

def sampling(values, strategy):
    """
    Quantos px internos do volume representam 1 unidade de altura.

    É só a resolução em Z. A altura desenhada e a medida não dependem dela.
    """
    total = float(np.sum(thicknesses(values, strategy))) if len(values) else 0.0
    return min(max(600, 8 * len(values)), 12000) / total if total else 1.0

def calculate(values, strategy, fac=1):
    """
    Início e espessura de cada camada em px, sem arredondar: [(início, espessura), ...].

    Uma camada pode ter espessura 0, quando a foto tem a mesma altura da vizinha. Se todas
    têm a mesma altura (nenhuma foi preenchida, por exemplo), cada camada fica com 1 px.
    """
    if len(values) == 0:
        return []

    thickness = thicknesses(np.array(values, dtype=float) * float(fac), strategy, fac)

    if not thickness.any():
        thickness = np.ones(len(thickness))
    starts = np.insert(np.cumsum(thickness[:-1]), 0, 0.0)

    return list(zip(starts.tolist(), thickness.tolist()))

if __name__ == "__main__":
    print(calculate([12.7, 11.6, 11.5, 11.4, 11.2, 11, 10.8, 10.5, 10, 9.5], 'centerAvg', 10))