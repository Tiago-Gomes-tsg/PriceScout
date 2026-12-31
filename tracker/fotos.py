"""Guarda no computador as fotos dos produtos mostrados no painel."""
import hashlib
import os
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

import requests
from django.conf import settings
from django.core.cache import cache

# Só baixa dos servidores de imagem das lojas.
SERVIDORES = (
    'mlstatic.com', 'kabum.com.br', 'terabyteshop.com.br', 'pichau.com.br', 'media-amazon.com',
    'aliexpress-media.com',
)
TIPOS = {
    'image/jpeg': '.jpg', 'image/png': '.png', 'image/webp': '.webp', 'image/avif': '.avif', 'image/gif': '.gif',
}
TIPO_POR_EXTENSAO = {extensao: tipo for tipo, extensao in TIPOS.items()}
TAMANHO_MAXIMO = 5 * 1024 * 1024


def pasta():
    return Path(settings.MEDIA_ROOT) / 'fotos'


def permitida(url):
    partes = urlsplit(url or '')
    servidor = partes.hostname or ''
    return partes.scheme == 'https' and any(servidor == s or servidor.endswith(f'.{s}') for s in SERVIDORES)


def baixar(url):
    """Conteúdo e extensão da foto, ou None se a loja não entregar uma imagem."""
    try:
        with requests.get(url, timeout=10, stream=True, allow_redirects=False) as resposta:
            if resposta.status_code in (403, 429):
                # A loja não quer downloads: para de pedir fotos a este servidor por um dia.
                cache.set(f'fotos-recusadas-{urlsplit(url).hostname}', True, 24 * 60 * 60)
            extensao = TIPOS.get(resposta.headers.get('Content-Type', '').split(';')[0].strip().lower())
            if resposta.status_code != 200 or not extensao:
                return None
            conteudo = b''
            for parte in resposta.iter_content(64 * 1024):
                conteudo += parte
                if len(conteudo) > TAMANHO_MAXIMO:
                    return None
            return conteudo, extensao
    except requests.RequestException:
        return None


def obter(url):
    """Caminho da foto guardada, baixando na primeira vez; None se não der."""
    nome = hashlib.sha256(url.encode()).hexdigest()
    guardada = next((pasta() / f'{nome}{ext}' for ext in TIPOS.values() if (pasta() / f'{nome}{ext}').exists()), None)
    if guardada:
        return guardada

    # Depois de uma falha, espera uma hora para não insistir com a loja.
    falhou = f'foto-falhou-{nome}'
    if cache.get(falhou) or cache.get(f'fotos-recusadas-{urlsplit(url).hostname}'):
        return None
    foto = baixar(url)
    if not foto:
        cache.set(falhou, True, 60 * 60)
        return None
    conteudo, extensao = foto

    pasta().mkdir(parents=True, exist_ok=True)
    # Grava à parte e renomeia, para nunca servir uma foto pela metade.
    descritor, temporario = tempfile.mkstemp(dir=pasta())
    with os.fdopen(descritor, 'wb') as arquivo:
        arquivo.write(conteudo)
    destino = pasta() / f'{nome}{extensao}'
    try:
        os.replace(temporario, destino)
    except PermissionError:
        # No Windows, acontece quando outro pedido já gravou e está lendo a mesma foto.
        Path(temporario).unlink(missing_ok=True)
        if not destino.exists():
            return None
    return destino


def arquivos():
    return [a for a in pasta().glob('*') if a.is_file()]


def espaco_ocupado():
    total = 0
    for arquivo in arquivos():
        try:
            total += arquivo.stat().st_size
        except FileNotFoundError:
            pass
    return total


def limpar():
    """Apaga as fotos; devolve False se alguma estava em uso (só no Windows)."""
    tudo = True
    for arquivo in arquivos():
        try:
            arquivo.unlink(missing_ok=True)
        except PermissionError:
            tudo = False
    return tudo
