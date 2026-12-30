import re

# A primeira palavra é o sinal mais confiável: no meio do nome, "PC", "cooler" e
# "suporte" também aparecem em placas avulsas.
PRIMEIRA_PALAVRA = {
    'pc': 'PC',
    'computador': 'PC',
    'notebook': 'NOTEBOOK',
    'laptop': 'NOTEBOOK',
    'bolsa': 'ACESSORIO',
    'capa': 'ACESSORIO',
    'caixa': 'ACESSORIO',
    'estojo': 'ACESSORIO',
    'suporte': 'ACESSORIO',
    'placa': 'PECA',
    'placas': 'PECA',
}
# Peças de refrigeração feitas para uma placa de vídeo.
REFRIGERACAO = re.compile(r'gpu block|water block|dissipador|refrigeração')
PLACA_DE_VIDEO = re.compile(r'\b(?:rtx|gtx|rx|gpu)')


def classificar(nome: str) -> str:
    """Devolve a categoria do anúncio pelo nome; na dúvida, peça avulsa."""
    nome = nome.lower()
    palavra = re.search(r'\w+', nome)
    if palavra and palavra.group() in PRIMEIRA_PALAVRA:
        return PRIMEIRA_PALAVRA[palavra.group()]
    if nome.startswith('mini pc'):
        return 'PC'
    if REFRIGERACAO.search(nome) and PLACA_DE_VIDEO.search(nome):
        return 'ACESSORIO'
    return 'PECA'
