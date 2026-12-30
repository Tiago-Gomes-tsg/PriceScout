import re

# A primeira palavra é o sinal confiável: no meio do nome, "PC", "cooler" e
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
}


def classificar(nome: str) -> str:
    """Devolve a categoria do anúncio pelo nome; na dúvida, peça avulsa."""
    palavra = re.search(r'\w+', nome.lower())
    return PRIMEIRA_PALAVRA.get(palavra.group(), 'PECA') if palavra else 'PECA'
