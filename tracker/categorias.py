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
# Peças feitas para uma placa de vídeo, sem a placa.
PARA_PLACA = re.compile(r'gpu block|water block|dissipador|refrigeração|kit de upgrade de gpu')
NOTEBOOK = re.compile(r'(?<!para )\b(?:notebooks?|laptops?)\b')
PLACA_DE_VIDEO = re.compile(r'\b(?:rtx|gtx|rx|gpu)')


def classificar(nome: str) -> str:
    """Devolve a categoria do anúncio pelo nome; na dúvida, peça avulsa."""
    nome = nome.lower()
    palavra = re.search(r'\w+', nome)
    if palavra and palavra.group() in PRIMEIRA_PALAVRA:
        return PRIMEIRA_PALAVRA[palavra.group()]
    if nome.startswith('mini pc'):
        return 'PC'
    if NOTEBOOK.search(nome):
        return 'NOTEBOOK'
    if PARA_PLACA.search(nome) and PLACA_DE_VIDEO.search(nome):
        return 'ACESSORIO'
    return 'PECA'
