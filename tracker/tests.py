import json
from datetime import timedelta
from decimal import Decimal
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import quote
from unittest.mock import MagicMock, patch

import requests
from django.contrib import admin
from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import SimpleTestCase, TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone
from selenium.common.exceptions import NoSuchElementException, TimeoutException
from selenium.webdriver.support.ui import WebDriverWait

import impostos
from scraper import HardwareScraper, LojaBloqueou
from tracker import fotos, protecao
from tracker.categorias import classificar
from tracker.models import Coleta, Produto
from tracker.views import desenhar_grafico


class ElementoFalso:
    """Imita só o que o scraper usa de um WebElement (e do WebDriver)."""

    def __init__(self, text='', filhos=None, **atributos):
        self.text = text
        self.filhos = filhos or {}
        self.atributos = atributos

    def find_elements(self, by, seletor):
        return self.filhos.get(seletor, [])

    def find_element(self, by, seletor):
        encontrados = self.find_elements(by, seletor)
        if not encontrados:
            raise NoSuchElementException(seletor)
        return encontrados[0]

    def get_attribute(self, nome):
        if nome == 'textContent':
            return self.text
        return self.atributos.get(nome)

    def get(self, url):
        pass

    status = 200
    title = ''
    current_url = ''

    def execute_script(self, script):
        return self.status if 'responseStatus' in script else None

    def quit(self):
        pass


def criar_scraper(pagina=None):
    # O __init__ real baixa o geckodriver, então é pulado aqui.
    scraper = HardwareScraper.__new__(HardwareScraper)
    scraper._iniciar_driver = lambda: pagina
    return scraper


class LimparPrecoTests(SimpleTestCase):
    def test_formatos_de_preco(self):
        casos = {
            'R$ 1.200,50': 1200.50,
            'R$ 999,90': 999.90,
            'R$ 1.200': 1200.0,
            'R$ 1.234.567': 1234567.0,
            '999.90': 999.90,
            'Consultar': 0.0,
            '': 0.0,
        }
        for texto, esperado in casos.items():
            with self.subTest(texto=texto):
                self.assertEqual(criar_scraper()._limpar_preco(texto), esperado)


class MercadoLivreTests(SimpleTestCase):
    def ler(self, *labels, texto='', importado=False, dolar=5.68):
        anuncio = ElementoFalso(texto, filhos={
            'poly-component__cbt': [ElementoFalso('Internacional China')] if importado else [],
            'poly-component__title': [ElementoFalso('RTX 4060', href='https://ml/1')],
            'poly-component__price': [ElementoFalso(filhos={
                '[aria-label]': [ElementoFalso(**{'aria-label': t}) for t in labels],
            })],
            'img': [ElementoFalso(src='https://ml/1.jpg')],
        })
        pagina = ElementoFalso(filhos={
            'ui-search-result__wrapper': [anuncio],
            'poly-component__cbt': [ElementoFalso()] if importado else [],
        })
        with patch('scraper.cotacao_dolar', side_effect=dolar if isinstance(dolar, Exception) else [dolar]):
            return criar_scraper(pagina).scraping_mercadolivre('rtx 4060')

    def buscar(self, *labels):
        [produto] = self.ler(*labels)
        return produto['preco_original'], produto['preco_atual']

    def test_importado_soma_o_imposto(self):
        # Anúncio real de 30/12/2026: a página soma R$ 1.995,39 de tributos aos R$ 2.375,46.
        [produto] = self.ler('Antes: 3000 reais', '2375 reais', texto='R$ 2.375 Grátis China', importado=True)

        self.assertTrue(produto['importado'])
        self.assertAlmostEqual(produto['preco_atual'], 4370.85, delta=5)
        self.assertAlmostEqual(produto['imposto'], 1995.39, delta=5)
        self.assertGreater(produto['preco_original'], produto['preco_atual'])
        self.assertFalse(produto['frete_a_conferir'])

    def test_nacional_fica_sem_imposto(self):
        [produto] = self.ler('3490 reais', texto='R$ 3.490 Chegará amanhã')

        self.assertEqual((produto['preco_atual'], produto['importado']), (3490.0, False))
        self.assertFalse(produto['frete_a_conferir'])

    def test_catalogo_sem_vendedor_tem_frete_a_conferir(self):
        [produto] = self.ler('3185 reais', texto='R$ 3.185 1 opção de compra')

        self.assertTrue(produto['frete_a_conferir'])

    def test_sem_cotacao_descarta_so_o_importado(self):
        self.assertEqual(self.ler('2375 reais', importado=True, dolar=requests.ConnectionError()), [])
        self.assertEqual(len(self.ler('3490 reais', dolar=requests.ConnectionError())), 1)

    def test_centavos_de_um_digito(self):
        self.assertEqual(
            self.buscar('Antes: 1500 reais', 'Agora: 1299 reais com 5 centavos'),
            (1500.0, 1299.05),
        )

    def test_milhar_com_ponto(self):
        self.assertEqual(
            self.buscar('Antes: 1.500 reais', 'Agora: 1.299 reais com 90 centavos'),
            (1500.0, 1299.90),
        )


class KabumTests(SimpleTestCase):
    def cartao(self, nome, preco, antigo='', codigo=1):
        # Estrutura vista na página real em 30/12/2026.
        return ElementoFalso(
            href=f'https://www.kabum.com.br/produto/{codigo}',
            filhos={
                'span.line-clamp-2': [ElementoFalso(nome)],
                'span.text-base.font-semibold': [ElementoFalso('R$'), ElementoFalso(preco)],
                'span.line-through': [ElementoFalso(antigo)],
                'img': [ElementoFalso(src='https://images.kabum.com.br/1.jpg')],
            },
        )

    @patch('scraper.time.sleep')
    def buscar(self, cartoes, _sleep):
        pagina = ElementoFalso(filhos={'main a[href^="/produto/"]': cartoes})
        return criar_scraper(pagina).scraping_kabum('rtx 4060')

    def test_le_cartao_com_desconto(self):
        [produto] = self.buscar([self.cartao('RTX 4060', '3.540,49', 'R$\xa04.000,00')])

        self.assertEqual(produto['nome'], 'RTX 4060')
        self.assertEqual(produto['preco_atual'], 3540.49)
        self.assertEqual(produto['preco_original'], 4000.0)
        self.assertEqual(produto['link'], 'https://www.kabum.com.br/produto/1')
        self.assertEqual(produto['imagem'], 'https://images.kabum.com.br/1.jpg')

    def test_sem_desconto_preco_antigo_vazio(self):
        [produto] = self.buscar([self.cartao('RTX 4060', '3.540,49')])

        self.assertEqual(produto['preco_original'], 3540.49)

    def test_le_a_pagina_inteira(self):
        produtos = self.buscar([self.cartao('RTX 4060', '3.540,49', codigo=n) for n in range(15)])

        self.assertEqual(len(produtos), 15)


class PichauTests(SimpleTestCase):
    def buscar(self, **extras):
        # Estrutura vista na página real em 30/12/2026.
        cartao = ElementoFalso(href='https://www.pichau.com.br/placa', filhos={
            'h2': [ElementoFalso('PCYES RTX 3050 8GB')],
            'div[class$="-price_vista"]': [ElementoFalso('R$\xa02.199,99')],
            'img': [ElementoFalso(src='https://media.pichau.com.br/1.jpg')],
            **{chave: [ElementoFalso(texto)] for chave, texto in extras.items()},
        })
        pagina = ElementoFalso(filhos={'a[data-cy="list-product"]': [cartao]})
        [produto] = criar_scraper(pagina).scraping_pichau('rtx 3050')
        return produto

    def test_le_cartao_com_desconto(self):
        produto = self.buscar(**{'[class*="price_from"] span': 'R$\xa03.411,75'})

        self.assertEqual(produto['nome'], 'PCYES RTX 3050 8GB')
        self.assertEqual((produto['preco_original'], produto['preco_atual']), (3411.75, 2199.99))
        self.assertEqual(produto['loja'], 'PC')
        self.assertEqual(produto['link'], 'https://www.pichau.com.br/placa')
        self.assertEqual(produto['imagem'], 'https://media.pichau.com.br/1.jpg')

    def test_sem_desconto_usa_preco_atual(self):
        self.assertEqual(self.buscar()['preco_original'], 2199.99)


class AmazonTests(SimpleTestCase):
    ATUAL = '[data-cy="price-recipe"] .a-price[data-a-size="xl"] .a-offscreen'
    RISCADO = '[data-cy="price-recipe"] .a-price[data-a-strike="true"] .a-offscreen'
    PARCELA = '[data-cy="price-recipe"] .a-price[data-a-size="b"]:not([data-a-strike]) .a-offscreen'

    def buscar(self, **precos):
        # Estrutura vista na página real em 30/12/2026.
        cartao = ElementoFalso(**{'data-asin': 'B0ABC'}, filhos={
            '[data-cy="title-recipe"] h2': [ElementoFalso('MSI RTX 3060 12GB')],
            'img': [ElementoFalso(src='https://m.media-amazon.com/1.jpg')],
            **{chave: [ElementoFalso(texto)] for chave, texto in precos.items()},
        })
        pagina = ElementoFalso(filhos={'div[data-component-type="s-search-result"]': [cartao]})
        return criar_scraper(pagina).scraping_amazon('rtx 3060')

    def test_le_cartao_com_desconto(self):
        [produto] = self.buscar(**{
            self.ATUAL: 'R$\xa02.815,99', self.RISCADO: 'R$\xa03.832,29', self.PARCELA: 'R$\xa0331,32',
        })

        self.assertEqual(produto['nome'], 'MSI RTX 3060 12GB')
        self.assertEqual((produto['preco_original'], produto['preco_atual']), (3832.29, 2815.99))
        self.assertEqual(produto['loja'], 'AM')
        self.assertEqual(produto['link'], 'https://www.amazon.com.br/dp/B0ABC')
        self.assertEqual(produto['imagem'], 'https://m.media-amazon.com/1.jpg')

    def test_total_parcelado_nao_conta_como_desconto(self):
        [produto] = self.buscar(**{
            self.ATUAL: 'R$\xa03.600,49', self.RISCADO: 'R$\xa03.789,99', self.PARCELA: 'R$\xa0315,83',
        })

        self.assertEqual(produto['preco_original'], 3600.49)

    def test_ignora_anuncio_sem_preco_em_destaque(self):
        self.assertEqual(self.buscar(), [])


class ImpostosTests(SimpleTestCase):
    def test_valores_mostrados_pelo_aliexpress(self):
        # Preço e imposto lidos nas páginas dos produtos em 30/12/2026.
        self.assertAlmostEqual(impostos.com_imposto(109.09, 6.14), 109.09 + 27.29, delta=0.1)
        self.assertAlmostEqual(impostos.com_imposto(2786.61, 6.14), 2786.61 + 2556.34, delta=1)

    def test_cotacao_do_banco_central(self):
        with patch('impostos.requests.get') as get:
            get.return_value.json.return_value = {'value': [{'cotacaoVenda': 6.14}]}
            self.assertEqual(impostos.cotacao_dolar(), 6.14)

        # O Banco Central responde com erro 400 se o espaço vier como "+".
        url = get.call_args.args[0]
        self.assertIn('dataHoraCotacao%20desc', url)
        self.assertNotIn('+', url)

    def test_sem_cotacao_da_erro(self):
        with patch('impostos.requests.get') as get:
            get.return_value.json.return_value = {'value': []}
            with self.assertRaises(RuntimeError):
                impostos.cotacao_dolar()


class PaginaAliExpress(ElementoFalso):
    """Navegador falso que troca de página conforme o endereço."""

    def __init__(self, geral, brasil=None):
        super().__init__()
        self.paginas = {False: geral, True: brasil}

    def get(self, url):
        itens = self.paginas['shipFromCountry=BR' in url]
        self.page_source = '<html></html>' if itens is None else (
            '<script>window._dida_config_._init_data_= { data: {"itemList":{"content":'
            + json.dumps(itens) + '}} }</script>'
        )


class AliExpressTests(SimpleTestCase):
    def item(self, nome, preco=2786.61, origem='CN', codigo='1', moeda='BRL'):
        # Estrutura vista na página real em 30/12/2026.
        return {
            'productId': codigo,
            'title': {'displayTitle': nome},
            'prices': {'salePrice': {'minPrice': preco, 'currencyCode': moeda}},
            'image': {'imgUrl': '//ae-pic-a1.aliexpress-media.com/kf/S1.jpg'},
            'trace': {'pdpParams': {'pdp_cdi': quote(json.dumps({'shipFrom': origem}))}},
        }

    def buscar(self, geral, brasil=None):
        # Espera curta para a página sem lista não atrasar os testes.
        with (patch('scraper.cotacao_dolar', return_value=6.14), patch('scraper.time.sleep'),
              patch('scraper.WebDriverWait', lambda driver, _: WebDriverWait(driver, 0.05, 0.01))):
            return criar_scraper(PaginaAliExpress(geral, brasil)).scraping_aliexpress('rtx 4060')

    def test_importado_soma_o_imposto_estimado(self):
        [produto] = self.buscar([self.item('Placa MSI RTX 4060')])

        self.assertTrue(produto['importado'])
        self.assertAlmostEqual(produto['preco_atual'], 5342.95, delta=1)
        self.assertAlmostEqual(produto['imposto'], 2556.34, delta=1)
        self.assertEqual(produto['preco_original'], produto['preco_atual'])
        self.assertEqual(produto['loja'], 'AE')
        self.assertEqual(produto['link'], 'https://pt.aliexpress.com/item/1.html')
        self.assertEqual(
            produto['imagem'], 'https://ae-pic-a1.aliexpress-media.com/kf/S1.jpg_480x480q75.jpg_.avif',
        )

    def test_produto_no_brasil_fica_sem_imposto(self):
        produtos = self.buscar([], [self.item('RTX 4060', 4091.07, 'BR', '2')])

        self.assertEqual([(p['preco_atual'], p['importado'], p['imposto']) for p in produtos], [(4091.07, False, 0)])

    def test_ignora_anuncio_com_varios_modelos(self):
        produtos = self.buscar([
            self.item('MAXSUN RTX 4070 4060TI 4060 3060 3060TI 3050 3070', 1965.80, codigo='1'),
            self.item('Placa de Vídeo Geforce RTX 4060, Design 4060/4070/4080', codigo='2'),
            self.item('Placa de Vídeo RTX 4060 Ti 8GB/16GB', codigo='3'),
            self.item('RTX 4060 4060Ti 8G 16G', codigo='4'),
        ])

        self.assertEqual([p['nome'] for p in produtos], ['Placa de Vídeo RTX 4060 Ti 8GB/16GB'])

    def test_ignora_usados(self):
        produtos = self.buscar([
            self.item('Placa de vídeo usada, RTX 4060 VENTUS', codigo='1'),
            self.item('RTX 4060 Eagle OC, produtos usados, sem reembolso', codigo='2'),
            self.item('RTX 4060 usada para jogos', codigo='3'),
        ])

        self.assertEqual([p['nome'] for p in produtos], ['RTX 4060 usada para jogos'])

    def test_frete_a_conferir(self):
        gratis = self.item('RTX 4060 A', codigo='1')
        gratis['sellingPoints'] = [{'sellingPointTagId': 'm0000376'}]
        pago = self.item('RTX 4060 B', codigo='2')

        produtos = self.buscar([gratis, pago], [self.item('RTX 4060 C', origem='BR', codigo='3')])

        self.assertEqual(
            {p['nome'][-1]: p['frete_a_conferir'] for p in produtos}, {'A': False, 'B': True, 'C': True},
        )

    def test_ignora_preco_em_outra_moeda(self):
        self.assertEqual(self.buscar([self.item('RTX 4060', moeda='USD')]), [])

    def test_pagina_sem_lista_da_erro(self):
        # Bloqueio ou mudança no site não pode parecer uma busca sem resultados.
        with self.assertRaises(TimeoutException):
            self.buscar(None)


class RelevanciaTests(SimpleTestCase):
    def filtrar(self, busca, *nomes):
        brutos = [dict(resultado('TB'), nome=nome, link=nome) for nome in nomes]
        return {p['nome'] for p in criar_scraper().processar_resultados(brutos, busca)}

    def test_numero_do_modelo_e_obrigatorio(self):
        self.assertEqual(
            self.filtrar('rtx 4060', 'Asus RTX 5060', 'PCYES RTX 4060 8GB', 'Galax RTX4060Ti'),
            {'PCYES RTX 4060 8GB', 'Galax RTX4060Ti'},
        )

    def test_anuncio_repetido_entra_uma_vez(self):
        # A Amazon repete na lista o mesmo produto como patrocinado.
        produtos = criar_scraper().processar_resultados([resultado('AM'), resultado('AM')], 'rtx 4060')

        self.assertEqual(len(produtos), 1)

    def test_link_sem_rastreio(self):
        # O Mercado Livre muda o trecho depois do "#" a cada busca.
        brutos = [dict(resultado('ML'), link=f'https://ml/p/1#tracking={n}') for n in range(2)]

        produtos = criar_scraper().processar_resultados(brutos, 'rtx 4060')

        self.assertEqual([p['link'] for p in produtos], ['https://ml/p/1'])

    def test_modelo_com_letra_e_obrigatorio(self):
        self.assertEqual(
            self.filtrar('ryzen 5 5600x', 'Ryzen 5 5600', 'Ryzen 5 5600XT', 'Ryzen 5 5600 X', 'Ryzen 5 5600X'),
            {'Ryzen 5 5600 X', 'Ryzen 5 5600X'},
        )


class TerabyteTests(SimpleTestCase):
    @patch('scraper.time.sleep')
    def test_mantem_produto_sem_preco_antigo(self, _sleep):
        anuncio = ElementoFalso(filhos={
            'product-item__name': [ElementoFalso('RTX 4060')],
            'product-item__new-price': [ElementoFalso('R$ 1.800,00')],
            'product-item__image': [ElementoFalso(href='https://tb/1')],
            'img': [ElementoFalso(src='https://tb/1.jpg')],
        })
        pagina = ElementoFalso(filhos={'product-item': [anuncio]})

        produtos = criar_scraper(pagina).scraping_terabyte('rtx 4060')

        self.assertEqual([p['preco_original'] for p in produtos], [1800.0])


def resultado(loja, preco=1800.0):
    """Um item no formato devolvido por processar_resultados."""
    return {
        'nome': f'RTX 4060 {loja}', 'preco_original': 2000.0, 'preco_atual': preco,
        'loja': loja, 'link': f'https://exemplo/{loja}', 'imagem': None,
        'relevancia': 6, 'score': 12.5,
    }


class BloqueioTests(SimpleTestCase):
    def buscar(self, **pagina):
        filhos = {'body': [ElementoFalso(pagina.pop('texto', ''))]}
        falsa = ElementoFalso(filhos=filhos)
        for nome, valor in pagina.items():
            setattr(falsa, nome, valor)
        with patch('scraper.WebDriverWait', lambda driver, _: WebDriverWait(driver, 0.02, 0.01)):
            return criar_scraper(falsa).scraping_kabum('rtx 4060')

    def test_reconhece_bloqueio(self):
        casos = [
            {'status': 403}, {'status': 429},
            {'texto': 'Não é possível acessar a página (Erro 403)'},
            {'texto': 'Login Necessário'},
            {'texto': 'Digite os caracteres do CAPTCHA'},
            {'title': 'Just a moment...'},
            {'current_url': 'https://loja/punish?x5secdata=1'},
            {'current_url': 'https://loja/gz/account-verification?go=busca'},
        ]
        for caso in casos:
            with self.subTest(caso=caso), self.assertRaises(LojaBloqueou):
                self.buscar(**caso)

    def test_pagina_sem_produtos_nao_e_bloqueio(self):
        with self.assertRaises(TimeoutException):
            self.buscar(texto='Nenhum resultado. Entrar | Login | Carrinho')


class ClassificarTests(SimpleTestCase):
    # Nomes de anúncios reais, coletados em 30/12/2026.
    CASOS = {
        'PECA': [
            'Placa De Vídeo PCyes Nvidia Geforce RTX 4060, Gddr6, 8GB, 128-bit',
            'Placa Gráfica RTX 4060 Ti 8GB GDDR6 para PC Gamer com Cooler',
            'Placa Gráfica Gpu Rtx4060ti 8g Gddr6 128bit Suporte Para Jog',
            'Placa Gráfica GT610 2GB 64bit Placa Gráfica de Computador Interface Multimídia',
            'Placa de vídeo externa Khadas Mind Graphics RTX 4060 Ti GPU Desktop, para laptop',
            'Asus Dual Geforce Rtx 4060 Ti Evo Oc Edition 8 Gb Gddr6',
            'Tarjeta Gráfica Msi Gaming Geforce Rtx 4060 8 Gb Gddr6',
            'Placa Gráfica Abovetop RTX 4060 8GB Baixo Perfil, para Mini PC',
            'Placa de Vídeo RTX 4060 com dissipador de calor e refrigeração a água',
            'Memória DDR4 16GB para notebook',
            'Kit Memória Kingston Fury 16GB (2x8GB) DDR4 com dissipador de calor',
            'Edição Para Fundadores Da Nvidia Geforce Rtx 4060 Ti',
        ],
        'PC': [
            'PC Gamer Pichau Musa, Intel i3-14100F, GeForce RTX 5060 8GB, 16GB DDR4, SSD 480GB',
            'Pc Gamer BluePC Intel Core I5 12400f 8gb Ddr4 Rtx 4060 8gb Ssd 960gb - Fonte 650w',
            'PC IA DESIGNER Intel Ultra 5 245K / NVIDIA RTX 5060 TI 16GB / 32GB DDR5',
            'Mini PC DDR4 RTX 4060 4050',
            'Computador Gamer Certox Stream Amd Ryzen 5 4500 Geforce RTX 4060 16gb Ddr4',
        ],
        'NOTEBOOK': [
            'Notebook Gamer MSI Thin A15 Amd Ryzen 7-7735hs, 16gb Ram, GeForce Rtx 4060',
            'Edição 2025 AS-US TIANXUAN 6 PRO Laptops para jogos RTX 5060',
        ],
        'ACESSORIO': [
            'Bolsa De Armazenamento Rígido Para Caixa Rtx4060 Rtx4070i Rt',
            'Capa rígida à prova de choque para RTX4060 / 4070i / 4080S / 4090 placa gráfica',
            'Caixa de armazenamento para RTX4060/RTX4070i/RTX4080S/RTX4090 capa rígida',
            'Estojo Leve De Absorção De Choque Para',
            'Suporte de placa gráfica de alumínio anodizado para 6090, White',
            'Conjunto de Refrigeração Personalizado para MSI RTX 4060 Dissipador',
            'Bykski GPU Block RTX 4060 Ti Ultra W Refrigeração a água',
            'Kit de Upgrade de GPU de Baixo Perfil V40 com RTX 4060 e Fonte de 300W',
            'Compatível com Colorful iGame RTX 4060 Ti conjunto de dissipador de calor',
        ],
    }

    def test_nomes_reais(self):
        for categoria, nomes in self.CASOS.items():
            for nome in nomes:
                with self.subTest(nome=nome):
                    self.assertEqual(classificar(nome), categoria)

    def test_nome_vazio_e_peca(self):
        self.assertEqual(classificar(''), 'PECA')


class BuscarPrecosTests(TestCase):
    def setUp(self):
        # O scraper real abre o Firefox e acessa as lojas.
        patcher = patch('scraper.HardwareScraper', autospec=True)
        self.scraper = patcher.start().return_value
        self.addCleanup(patcher.stop)
        self.sleep = self.enterContext(patch('tracker.protecao.time.sleep'))
        self.scraper.scraping_mercadolivre.return_value = [resultado('ML')]
        self.scraper.scraping_kabum.return_value = [resultado('KB', 1799.9)]
        self.scraper.scraping_terabyte.return_value = [resultado('TB')]
        self.scraper.scraping_pichau.return_value = [resultado('PC')]
        self.scraper.scraping_amazon.return_value = [resultado('AM')]
        self.scraper.scraping_aliexpress.return_value = [
            dict(resultado('AE', 5342.95), importado=True, imposto=2556.34, frete_a_conferir=True),
        ]

    def rodar(self, *args):
        self.stdout, self.stderr = StringIO(), StringIO()
        call_command('buscar_precos', *args, stdout=self.stdout, stderr=self.stderr)

    def test_grava_resultados_de_todas_as_lojas(self):
        self.rodar('rtx 4060')

        self.assertEqual(
            set(Produto.objects.values_list('loja', flat=True)), {'ML', 'KB', 'TB', 'PC', 'AM', 'AE'},
        )
        produto = Produto.objects.get(loja='KB')
        self.assertEqual(produto.nome, 'RTX 4060 KB')
        self.assertEqual(produto.preco_atual, Decimal('1799.90'))
        self.assertEqual(produto.preco_original, Decimal('2000.00'))
        self.assertEqual(produto.link, 'https://exemplo/KB')
        self.assertEqual(produto.score, 12.5)

    def test_grava_imposto_do_importado(self):
        self.rodar('rtx 4060')

        importado = Produto.objects.get(loja='AE')
        self.assertTrue(importado.importado)
        self.assertEqual(importado.imposto, Decimal('2556.34'))
        self.assertTrue(importado.frete_a_conferir)
        self.assertFalse(Produto.objects.get(loja='KB').importado)

    def test_grava_categoria(self):
        self.scraper.scraping_kabum.return_value = [
            dict(resultado('KB'), nome='PC Gamer RTX 4060'), resultado('KB'),
        ]

        self.rodar('rtx 4060', '--loja', 'KB')

        self.assertEqual(
            set(Produto.objects.values_list('nome', 'categoria')),
            {('PC Gamer RTX 4060', 'PC'), ('RTX 4060 KB', 'PECA')},
        )

    def test_nova_busca_preserva_historico(self):
        self.rodar('rtx 4060')
        self.rodar('rtx 4060', '--forcar')

        self.assertEqual(Produto.objects.filter(loja='KB').count(), 2)

    def test_busca_so_nas_lojas_escolhidas(self):
        self.rodar('rtx 4060', '--loja', 'KB', 'TB')

        self.assertEqual(set(Produto.objects.values_list('loja', flat=True)), {'KB', 'TB'})

    def test_falha_em_uma_loja_nao_perde_as_outras(self):
        self.scraper.scraping_kabum.side_effect = RuntimeError('tempo esgotado')

        self.rodar('rtx 4060')

        self.assertEqual(set(Produto.objects.values_list('loja', flat=True)), {'ML', 'TB', 'PC', 'AM', 'AE'})
        self.assertIn('KaBuM', self.stderr.getvalue())

    def test_reaproveita_busca_recente(self):
        self.rodar('rtx 4060', '--loja', 'KB')
        self.rodar('  RTX   4060 ', '--loja', 'KB')

        self.assertEqual(self.scraper.scraping_kabum.call_count, 1)
        self.assertIn('já foi feita', self.stdout.getvalue())

    def test_busca_sem_resultado_avisa_e_nao_repete(self):
        self.scraper.scraping_kabum.side_effect = TimeoutException(stacktrace=['detalhe técnico'])

        self.rodar('produto inexistente', '--loja', 'KB')
        self.assertIn('nenhum produto encontrado', self.stdout.getvalue())
        self.assertNotIn('detalhe técnico', self.stdout.getvalue() + self.stderr.getvalue())

        self.rodar('produto inexistente', '--loja', 'KB')
        self.assertEqual(self.scraper.scraping_kabum.call_count, 1)

    def test_busca_antiga_e_refeita(self):
        self.rodar('rtx 4060', '--loja', 'KB')
        Coleta.objects.update(quando=timezone.now() - protecao.REAPROVEITA)
        self.rodar('rtx 4060', '--loja', 'KB')

        self.assertEqual(self.scraper.scraping_kabum.call_count, 2)

    def test_espera_entre_acessos_a_mesma_loja(self):
        self.rodar('rtx 4060', '--loja', 'KB', 'TB')
        self.sleep.assert_not_called()

        self.rodar('rtx 5060', '--loja', 'KB')

        [segundos] = self.sleep.call_args.args
        self.assertAlmostEqual(segundos, protecao.INTERVALO.total_seconds(), delta=5)

    def test_limite_diario_por_loja(self):
        for n in range(protecao.LIMITE_DIARIO):
            Coleta.objects.create(loja='KB', termo=str(n))

        with self.assertRaises(CommandError):
            self.rodar('rtx 4060', '--loja', 'KB', '--forcar')

        self.scraper.scraping_kabum.assert_not_called()

    def test_loja_que_bloqueou_fica_em_pausa_mesmo_forcando(self):
        self.scraper.scraping_kabum.side_effect = LojaBloqueou('a loja respondeu com erro 403')
        self.rodar('rtx 4060')
        self.scraper.scraping_kabum.reset_mock()

        with self.assertRaises(CommandError):
            self.rodar('rtx 5060', '--loja', 'KB', '--forcar')

        self.scraper.scraping_kabum.assert_not_called()
        self.assertIn('em pausa até', self.stderr.getvalue())
        self.assertContains(self.client.get(reverse('painel')), 'KaBuM está em pausa até')

        Coleta.objects.update(quando=timezone.now() - protecao.PAUSA)
        self.scraper.scraping_kabum.side_effect = None
        self.rodar('rtx 5060', '--loja', 'KB')
        self.scraper.scraping_kabum.assert_called_once()
        self.assertNotContains(self.client.get(reverse('painel')), 'está em pausa')

    def test_erro_quando_todas_as_lojas_falham(self):
        self.scraper.scraping_kabum.side_effect = RuntimeError('tempo esgotado')

        with self.assertRaises(CommandError):
            self.rodar('rtx 4060', '--loja', 'KB')


class AdminTests(SimpleTestCase):
    def test_produto_aparece_no_admin(self):
        self.assertTrue(admin.site.is_registered(Produto))


def criar_produto(nome='RTX 4060', preco=2000, dias=0, **campos):
    """Grava um produto coletado há `dias` dias."""
    campos.setdefault('loja', 'KB')
    campos.setdefault('link', f'https://exemplo/{nome}')
    produto = Produto.objects.create(nome=nome, preco_atual=preco, **campos)
    # data_coleta é preenchida sozinha na criação, então só muda com update.
    Produto.objects.filter(pk=produto.pk).update(data_coleta=timezone.now() - timedelta(days=dias))
    produto.refresh_from_db()
    return produto


class PainelTests(TestCase):
    def nomes(self, **filtros):
        resposta = self.client.get(reverse('painel'), filtros)
        self.assertEqual(resposta.status_code, 200)
        return [p.nome for p in resposta.context['pagina']]

    def test_mostra_so_a_coleta_mais_recente_de_cada_anuncio(self):
        criar_produto(preco=1500, dias=2)
        criar_produto(preco=1800)

        resposta = self.client.get(reverse('painel'))

        self.assertEqual([p.preco_atual for p in resposta.context['pagina']], [1800])

    def test_padrao_mostra_pecas_da_ultima_semana_pelo_menor_preco(self):
        criar_produto('Cara', 3000)
        criar_produto('Barata', 1000)
        criar_produto('PC Gamer', 500, categoria='PC')
        criar_produto('Antiga', 100, dias=8)

        self.assertEqual(self.nomes(), ['Barata', 'Cara'])

    def test_filtros(self):
        criar_produto('Placa RTX 4060', 2000)
        criar_produto('Placa RTX 5060', 3000, loja='TB')
        criar_produto('PC RTX 4060', 7000, categoria='PC')
        criar_produto('Placa RTX 3060', 1000, dias=20)

        self.assertEqual(self.nomes(q='4060 placa'), ['Placa RTX 4060'])
        self.assertEqual(self.nomes(loja='TB'), ['Placa RTX 5060'])
        self.assertEqual(self.nomes(categoria='PC'), ['PC RTX 4060'])
        self.assertEqual(self.nomes(categoria='todas'), ['Placa RTX 4060', 'Placa RTX 5060', 'PC RTX 4060'])
        self.assertEqual(self.nomes(dias='30')[0], 'Placa RTX 3060')

    def test_ordena_por_maior_desconto(self):
        criar_produto('Sem desconto', 100)
        criar_produto('Dez por cento', 900, preco_original=1000)
        criar_produto('Metade', 1000, preco_original=2000)

        self.assertEqual(self.nomes(ordem='desconto'), ['Metade', 'Dez por cento', 'Sem desconto'])

    def test_marca_e_esconde_importados(self):
        criar_produto('Nacional', 3000)
        criar_produto('De fora', 2000, loja='AE', importado=True, imposto=900)

        self.assertContains(self.client.get(reverse('painel')), 'R$ 900,00 de imposto estimado')
        self.assertEqual(self.nomes(), ['De fora', 'Nacional'])
        self.assertEqual(self.nomes(nacional='on'), ['Nacional'])

    def test_frete_a_conferir_fica_fora_do_destaque_e_no_fim(self):
        # Já houve placa de R$ 3.596 com frete de R$ 8.304.
        criar_produto('Frete desconhecido', 1000, loja='AE', frete_a_conferir=True)
        criar_produto('Segura', 3000)

        resposta = self.client.get(reverse('painel'))

        self.assertEqual(resposta.context['melhor'].nome, 'Segura')
        self.assertEqual([p.nome for p in resposta.context['pagina']], ['Segura', 'Frete desconhecido'])
        self.assertContains(resposta, 'Frete não incluído')

    def test_filtro_invalido_usa_o_padrao(self):
        criar_produto()

        self.assertEqual(self.nomes(loja='XX', dias='abc', ordem='?', page='999'), ['RTX 4060'])

    def test_preco_em_formato_brasileiro(self):
        criar_produto(preco=Decimal('3540.49'), preco_original=4000)

        resposta = self.client.get(reverse('painel'))

        self.assertContains(resposta, '3.540,49')
        self.assertContains(resposta, '11% de desconto')

    def test_sem_nenhum_registro_ensina_a_buscar(self):
        self.assertContains(self.client.get(reverse('painel')), 'buscar_precos')

    def test_filtro_sem_resultado_oferece_limpar(self):
        criar_produto()

        self.assertContains(self.client.get(reverse('painel'), {'q': 'xyz'}), 'Limpar filtros')


class HistoricoTests(TestCase):
    def test_mostra_as_coletas_do_mesmo_anuncio(self):
        criar_produto(preco=2500, dias=3)
        atual = criar_produto(preco=2000)
        criar_produto('Outra', 10)

        resposta = self.client.get(reverse('historico', args=[atual.pk]))

        self.assertEqual([p.preco_atual for p in resposta.context['coletas']], [2000, 2500])
        self.assertEqual(resposta.context['menor'].preco_atual, 2000)
        self.assertIn('plotly', resposta.context['grafico'].lower())

    def test_eixo_com_preco_igual_tem_folga(self):
        coletas = [criar_produto(preco=7892, dias=1), criar_produto(preco=7892)]

        with patch('tracker.views.go.Figure.update_layout') as layout:
            desenhar_grafico(coletas)

        inicio, fim = layout.call_args.kwargs['yaxis']['range']
        self.assertGreater(fim - inicio, 100)

    def test_uma_coleta_nao_tem_grafico(self):
        produto = criar_produto()

        resposta = self.client.get(reverse('historico', args=[produto.pk]))

        self.assertEqual(resposta.context['grafico'], '')

    def test_produto_inexistente(self):
        self.assertEqual(self.client.get(reverse('historico', args=[999])).status_code, 404)


class FotosTests(TestCase):
    URL = 'https://images.kabum.com.br/1.jpg'

    def setUp(self):
        cache.clear()
        pasta = TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        self.fotos = Path(pasta.name) / 'fotos'
        self.enterContext(self.settings(MEDIA_ROOT=pasta.name))
        # O download real depende da internet e das lojas.
        patcher = patch('tracker.fotos.requests.get')
        self.get = patcher.start()
        self.addCleanup(patcher.stop)
        self.responder()

    def responder(self, tipo='image/jpeg', partes=(b'foto',), status=200):
        resposta = MagicMock(status_code=status, headers={'Content-Type': tipo})
        resposta.iter_content.return_value = iter(partes)
        self.get.return_value.__enter__.return_value = resposta

    def abrir(self, url=URL):
        produto = criar_produto(imagem=url)
        return self.client.get(reverse('foto', args=[produto.pk]))

    def arquivos(self):
        return list(self.fotos.glob('*'))

    def test_baixa_uma_vez_e_reaproveita(self):
        self.abrir()
        resposta = self.abrir()

        self.assertEqual(resposta.content, b'foto')
        self.assertEqual(resposta['Content-Type'], 'image/jpeg')
        self.assertEqual(self.get.call_count, 1)

    def test_nao_baixa_de_endereco_fora_das_lojas(self):
        for url in ['https://exemplo.com/1.jpg', 'http://images.kabum.com.br/1.jpg',
                    'https://127.0.0.1/1.jpg', 'https://falsokabum.com.br/1.jpg']:
            with self.subTest(url=url):
                self.assertEqual(self.abrir(url).status_code, 404)
        self.get.assert_not_called()

    def test_produto_sem_foto(self):
        self.assertEqual(self.abrir(None).status_code, 404)

    def test_nao_guarda_resposta_invalida(self):
        casos = [
            {'tipo': 'text/html'}, {'tipo': 'image/svg+xml'}, {'status': 403},
            {'partes': [b'x' * 1024 * 1024] * 6},
        ]
        for caso in casos:
            with self.subTest(caso=list(caso)):
                cache.clear()
                self.responder(**caso)
                self.assertRedirects(self.abrir(), self.URL, fetch_redirect_response=False)
                self.assertEqual(self.arquivos(), [])

    def test_loja_fora_do_ar(self):
        self.get.side_effect = requests.ConnectionError

        self.assertRedirects(self.abrir(), self.URL, fetch_redirect_response=False)

    def test_nao_insiste_no_download_que_falhou(self):
        self.responder(status=403)
        self.abrir()
        self.abrir()

        self.assertEqual(self.get.call_count, 1)

    def test_para_de_pedir_fotos_ao_servidor_que_recusou(self):
        self.responder(status=403)
        self.abrir('https://images.kabum.com.br/1.jpg')
        self.abrir('https://images.kabum.com.br/2.jpg')
        self.assertEqual(self.get.call_count, 1)

        self.responder()
        self.abrir('https://media.pichau.com.br/3.jpg')
        self.assertEqual(self.get.call_count, 2)

    def test_mesma_foto_baixada_ao_mesmo_tempo(self):
        # No Windows, trocar um arquivo aberto por outro pedido dá PermissionError.
        def outro_pedido_chegou_antes(origem, destino):
            Path(destino).write_bytes(b'foto')
            raise PermissionError

        with patch('tracker.fotos.os.replace', side_effect=outro_pedido_chegou_antes):
            resposta = self.abrir()

        self.assertEqual(resposta.content, b'foto')
        self.assertEqual(len(self.arquivos()), 1)

    def test_limpar_pula_foto_em_uso(self):
        self.abrir()

        with patch('tracker.fotos.Path.unlink', side_effect=PermissionError):
            resposta = self.client.post(reverse('limpar_fotos'), follow=True)

        self.assertContains(resposta, 'Algumas fotos estavam em uso')

    def test_limpar_apaga_so_as_fotos(self):
        self.abrir()
        outro = self.fotos.parent / 'outro.txt'
        outro.write_text('fica')

        resposta = self.client.post(reverse('limpar_fotos'), follow=True)

        self.assertEqual(self.arquivos(), [])
        self.assertTrue(outro.exists())
        self.assertEqual(Produto.objects.count(), 1)
        self.assertContains(resposta, 'Fotos apagadas')

    def test_espaco_ignora_arquivo_que_sumiu(self):
        # Um download em andamento renomeia o arquivo temporário entre a listagem e a leitura.
        with patch('tracker.fotos.arquivos', return_value=[self.fotos / 'sumiu']):
            self.assertEqual(fotos.espaco_ocupado(), 0)

    def test_limpar_exige_post(self):
        self.abrir()

        self.assertEqual(self.client.get(reverse('limpar_fotos')).status_code, 405)
        self.assertEqual(len(self.arquivos()), 1)

    def test_painel_mostra_o_espaco_ocupado(self):
        self.responder(partes=[b'x' * 2048])
        self.abrir()

        self.assertContains(self.client.get(reverse('painel')), '2,0\xa0KB')


class MigracaoLinksTests(TransactionTestCase):
    def test_remove_rastreio_dos_links_antigos(self):
        executor = MigrationExecutor(connection)
        executor.migrate([('tracker', '0005_produto_categoria')])
        self.addCleanup(lambda: MigrationExecutor(connection).migrate(
            MigrationExecutor(connection).loader.graph.leaf_nodes()))
        antigo = executor.loader.project_state([('tracker', '0005_produto_categoria')]).apps.get_model('tracker', 'Produto')
        for link in ['https://ml/1#a=1', 'https://ml/1#a=2', 'https://kb/2']:
            antigo.objects.create(nome='x', preco_atual=1, loja='ML', link=link)

        executor = MigrationExecutor(connection)
        executor.migrate([('tracker', '0006_links_sem_rastreio')])

        self.assertEqual(
            sorted(Produto.objects.values_list('link', flat=True)),
            ['https://kb/2', 'https://ml/1', 'https://ml/1'],
        )
