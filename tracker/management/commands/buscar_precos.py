from django.core.management.base import BaseCommand, CommandError

import scraper
from tracker.categorias import classificar
from tracker.models import Produto

BUSCAS = {
    'ML': 'scraping_mercadolivre',
    'KB': 'scraping_kabum',
    'TB': 'scraping_terabyte',
    'PC': 'scraping_pichau',
    'AM': 'scraping_amazon',
    'AE': 'scraping_aliexpress',
}


class Command(BaseCommand):
    help = 'Busca um item nas lojas e grava os preços encontrados no banco.'

    def add_arguments(self, parser):
        parser.add_argument('item', help='O que buscar, ex.: "rtx 4060"')
        parser.add_argument(
            '--loja', nargs='+', choices=list(BUSCAS), default=list(BUSCAS),
            help='Lojas onde buscar (padrão: todas).',
        )

    def handle(self, *args, item, loja, **options):
        nomes = dict(Produto.LOJAS_CHOICES)
        robo = scraper.HardwareScraper()
        falhas = 0

        for sigla in loja:
            try:
                resultados = getattr(robo, BUSCAS[sigla])(item)
            except Exception as erro:
                falhas += 1
                self.stderr.write(f'{nomes[sigla]}: falhou ({type(erro).__name__}: {erro})')
                continue

            # Cada busca cria registros novos, para manter o histórico de preços.
            produtos = [
                Produto(
                    nome=r['nome'],
                    categoria=classificar(r['nome']),
                    preco_atual=r['preco_atual'],
                    preco_original=r['preco_original'],
                    loja=r['loja'],
                    link=r['link'],
                    imagem=r['imagem'],
                    score=r['score'],
                    importado=r.get('importado', False),
                    imposto=r.get('imposto', 0),
                    frete_a_conferir=r.get('frete_a_conferir', False),
                )
                for r in resultados
            ]
            Produto.objects.bulk_create(produtos)
            pecas = sum(p.categoria == 'PECA' for p in produtos)
            self.stdout.write(f'{nomes[sigla]}: {len(produtos)} produtos gravados, {pecas} deles peças avulsas')

        if falhas == len(loja):
            raise CommandError('Nenhuma loja pôde ser consultada.')
