"""Números como o usuário os escreve e lê, no separador decimal do idioma."""
import numpy as np

import i18n


def number(value, digits=3):
    """Número no separador do idioma e sem zeros sobrando: 0.5850 vira 0,585 em português."""
    text = f"{value:.{digits}f}"
    if '.' in text:
        text = text.rstrip('0').rstrip('.')
    return ('0' if text == '-0' else text).replace('.', i18n.decimal())


def significant(value):
    """Como number(), com cerca de 4 algarismos significativos para qualquer ordem de grandeza."""
    return number(value, max(0, 3 - int(np.floor(np.log10(abs(value))))) if value else 0)


def shown(value):
    """(número, unidade) como aparece na tela."""
    return f"{significant(value[0])} {value[1]}".rstrip()


def parse_height(text):
    """Valor digitado, com vírgula ou ponto. None se vazio; ValueError se não for número."""
    text = text.strip().replace(',', '.')
    if not text:
        return None
    value = float(text)
    if not np.isfinite(value):
        raise ValueError(text)
    return value
