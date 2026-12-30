"""Estimativa do imposto de compras internacionais pelo Remessa Conforme.

Regras em vigor em dezembro de 2026 (Lei 15.502/2026): até US$ 50 não há imposto
de importação; acima, 60% com desconto de US$ 30. O ICMS incide sobre o total e
varia de 17% a 20% conforme o estado; aqui se usa o maior.
"""
from datetime import date, timedelta

import requests

LIMITE_ISENCAO = 50
ALIQUOTA_IMPORTACAO = 0.60
DESCONTO = 30
ICMS = 0.20

BANCO_CENTRAL = (
    'https://olinda.bcb.gov.br/olinda/servico/PTAX/versao/v1/odata/'
    'CotacaoDolarPeriodo(dataInicial=@i,dataFinalCotacao=@f)'
)


def cotacao_dolar():
    """Última cotação de venda do dólar publicada pelo Banco Central."""
    hoje = date.today()
    resposta = requests.get(BANCO_CENTRAL, timeout=15, params={
        # Sem cotação em fins de semana e feriados, por isso o intervalo.
        '@i': f"'{hoje - timedelta(days=10):%m-%d-%Y}'",
        '@f': f"'{hoje:%m-%d-%Y}'",
        '$top': 1,
        '$orderby': 'dataHoraCotacao desc',
        '$format': 'json',
    })
    resposta.raise_for_status()
    cotacoes = resposta.json()['value']
    if not cotacoes:
        raise RuntimeError('O Banco Central não informou a cotação do dólar.')
    return cotacoes[0]['cotacaoVenda']


def com_imposto(preco, dolar):
    """Preço em reais somado ao imposto estimado, sem contar o frete."""
    importacao = 0
    if preco / dolar > LIMITE_ISENCAO:
        importacao = preco * ALIQUOTA_IMPORTACAO - DESCONTO * dolar
    # O ICMS é calculado "por dentro": faz parte da própria base.
    return round((preco + importacao) / (1 - ICMS), 2)
