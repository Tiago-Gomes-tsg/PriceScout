"""Guarda no computador as fotos dos produtos mostrados no painel."""
import hashlib
import os
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

import requests
from django.conf import settings

# Só baixa dos servidores de imagem das lojas.
SERVIDORES = ('mlstatic.com', 'kabum.com.br', 'terabyteshop.com.br', 'pichau.com.br', 'media-amazon.com')
TIPOS = {
    'image/jpeg': '.jpg', 'image/png': '.png', 'image/webp': '.webp', 'image/avif': '.avif', 'image/gif': '.gif',
}
TAMANHO_MAXIMO = 5 * 1024 * 1024


def pasta():
    return Path(settings.MEDIA_ROOT) / 'fotos'


def permitida(url):
    partes = urlsplit(url or '')
    servidor = partes.hostname or ''
    return partes.scheme == 'https' and any(servidor == s or servidor.endswith(f'.{s}') for s in SERVIDORES)


def obter(url):
    """Caminho da foto guardada, baixando na primeira vez; None se não der."""
    if not permitida(url):
        return None

    nome = hashlib.sha256(url.encode()).hexdigest()
    guardada = next((pasta() / f'{nome}{ext}' for ext in TIPOS.values() if (pasta() / f'{nome}{ext}').exists()), None)
    if guardada:
        return guardada

    try:
        with requests.get(url, timeout=10, stream=True, allow_redirects=False) as resposta:
            extensao = TIPOS.get(resposta.headers.get('Content-Type', '').split(';')[0].strip().lower())
            if resposta.status_code != 200 or not extensao:
                return None
            conteudo = b''
            for parte in resposta.iter_content(64 * 1024):
                conteudo += parte
                if len(conteudo) > TAMANHO_MAXIMO:
                    return None
    except requests.RequestException:
        return None

    pasta().mkdir(parents=True, exist_ok=True)
    # Grava à parte e renomeia, para nunca servir uma foto pela metade.
    descritor, temporario = tempfile.mkstemp(dir=pasta())
    with os.fdopen(descritor, 'wb') as arquivo:
        arquivo.write(conteudo)
    destino = pasta() / f'{nome}{extensao}'
    os.replace(temporario, destino)
    return destino


def arquivos():
    return [a for a in pasta().glob('*') if a.is_file()]


def espaco_ocupado():
    return sum(a.stat().st_size for a in arquivos())


def limpar():
    for arquivo in arquivos():
        arquivo.unlink(missing_ok=True)
