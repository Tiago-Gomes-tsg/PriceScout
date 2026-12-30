from decimal import Decimal
from io import StringIO
from unittest.mock import patch

from django.contrib import admin
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase
from selenium.common.exceptions import NoSuchElementException

from scraper import HardwareScraper
from tracker.models import Produto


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

    def execute_script(self, script):
        pass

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
    def buscar(self, *labels):
        anuncio = ElementoFalso(filhos={
            'poly-component__title': [ElementoFalso('RTX 4060', href='https://ml/1')],
            'poly-component__price': [ElementoFalso(filhos={
                '[aria-label]': [ElementoFalso(**{'aria-label': t}) for t in labels],
            })],
            'img': [ElementoFalso(src='https://ml/1.jpg')],
        })
        pagina = ElementoFalso(filhos={'ui-search-result__wrapper': [anuncio]})
        [produto] = criar_scraper(pagina).scraping_mercadolivre('rtx 4060')
        return produto['preco_original'], produto['preco_atual']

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


class BuscarPrecosTests(TestCase):
    def setUp(self):
        # O scraper real abre o Firefox e acessa as lojas.
        patcher = patch('scraper.HardwareScraper', autospec=True)
        self.scraper = patcher.start().return_value
        self.addCleanup(patcher.stop)
        self.scraper.scraping_mercadolivre.return_value = [resultado('ML')]
        self.scraper.scraping_kabum.return_value = [resultado('KB', 1799.9)]
        self.scraper.scraping_terabyte.return_value = [resultado('TB')]
        self.scraper.scraping_pichau.return_value = [resultado('PC')]
        self.scraper.scraping_amazon.return_value = [resultado('AM')]

    def rodar(self, *args):
        self.stderr = StringIO()
        call_command('buscar_precos', *args, stdout=StringIO(), stderr=self.stderr)

    def test_grava_resultados_de_todas_as_lojas(self):
        self.rodar('rtx 4060')

        self.assertEqual(
            set(Produto.objects.values_list('loja', flat=True)), {'ML', 'KB', 'TB', 'PC', 'AM'},
        )
        produto = Produto.objects.get(loja='KB')
        self.assertEqual(produto.nome, 'RTX 4060 KB')
        self.assertEqual(produto.preco_atual, Decimal('1799.90'))
        self.assertEqual(produto.preco_original, Decimal('2000.00'))
        self.assertEqual(produto.link, 'https://exemplo/KB')
        self.assertEqual(produto.score, 12.5)

    def test_nova_busca_preserva_historico(self):
        self.rodar('rtx 4060')
        self.rodar('rtx 4060')

        self.assertEqual(Produto.objects.filter(loja='KB').count(), 2)

    def test_busca_so_nas_lojas_escolhidas(self):
        self.rodar('rtx 4060', '--loja', 'KB', 'TB')

        self.assertEqual(set(Produto.objects.values_list('loja', flat=True)), {'KB', 'TB'})

    def test_falha_em_uma_loja_nao_perde_as_outras(self):
        self.scraper.scraping_kabum.side_effect = RuntimeError('tempo esgotado')

        self.rodar('rtx 4060')

        self.assertEqual(set(Produto.objects.values_list('loja', flat=True)), {'ML', 'TB', 'PC', 'AM'})
        self.assertIn('KaBuM', self.stderr.getvalue())

    def test_erro_quando_todas_as_lojas_falham(self):
        self.scraper.scraping_kabum.side_effect = RuntimeError('tempo esgotado')

        with self.assertRaises(CommandError):
            self.rodar('rtx 4060', '--loja', 'KB')


class AdminTests(SimpleTestCase):
    def test_produto_aparece_no_admin(self):
        self.assertTrue(admin.site.is_registered(Produto))
