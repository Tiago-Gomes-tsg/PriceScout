"""Estimativa do imposto de compras internacionais pelo Remessa Conforme.

Regras em vigor em dezembro de 2026 (Lei 15.502/2026): até US$ 50 não há imposto
de importação; acima, 60% com desconto de US$ 30. O ICMS incide sobre o total e
varia de 17% a 20% conforme o estado. Cada loja usa a sua alíquota na estimativa.
"""
from datetime import date, timedelta
from urllib.parse import quote, urlencode

import requests

LIMITE_ISENCAO = 50
ALIQUOTA_IMPORTACAO = 0.60
DESCONTO = 30
ICMS = 0.20
# Alíquota que explica o total mostrado pelo Mercado Livre em 30/12/2026.
ICMS_MERCADO_LIVRE = 0.17

BANCO_CENTRAL = (
    'https://olinda.bcb.gov.br/olinda/servico/PTAX/versao/v1/odata/'
    'CotacaoDolarPeriodo(dataInicial=@i,dataFinalCotacao=@f)'
)


def cotacao_dolar():
    """Última cotação de venda do dólar publicada pelo Banco Central."""
    hoje = date.today()
    parametros = {
        # Sem cotação em fins de semana e feriados, por isso o intervalo.
        '@i': f"'{hoje - timedelta(days=10):%m-%d-%Y}'",
        '@f': f"'{hoje:%m-%d-%Y}'",
        '$top': 1,
        '$orderby': 'dataHoraCotacao desc',
        '$format': 'json',
    }
    # O serviço só aceita espaço como %20, e o requests enviaria "+".
    resposta = requests.get(f'{BANCO_CENTRAL}?{urlencode(parametros, quote_via=quote)}', timeout=15)
    resposta.raise_for_status()
    cotacoes = resposta.json()['value']
    if not cotacoes:
        raise RuntimeError('O Banco Central não informou a cotação do dólar.')
    return cotacoes[0]['cotacaoVenda']


def com_imposto(preco, dolar, icms=ICMS):
    """Preço em reais somado ao imposto estimado, sem contar o frete."""
    importacao = 0
    if preco / dolar > LIMITE_ISENCAO:
        importacao = preco * ALIQUOTA_IMPORTACAO - DESCONTO * dolar
    # O ICMS é calculado "por dentro": faz parte da própria base.
    return round((preco + importacao) / (1 - icms), 2)
