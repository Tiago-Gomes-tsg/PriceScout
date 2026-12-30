from unittest.mock import patch

from django.test import SimpleTestCase
from selenium.common.exceptions import NoSuchElementException

from scraper import HardwareScraper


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
