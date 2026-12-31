from django.core.management.base import BaseCommand, CommandError
from selenium.common.exceptions import TimeoutException

import scraper
from tracker import protecao
from tracker.categorias import classificar
from tracker.models import Coleta, Produto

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
        parser.add_argument(
            '--forcar', action='store_true', help='Refaz a busca mesmo que haja uma recente.',
        )

    def handle(self, *args, item, loja, forcar, **options):
        nomes = dict(Produto.LOJAS_CHOICES)
        robo = None
        falhas = 0

        for sigla in loja:
            recente = None if forcar else protecao.busca_recente(sigla, item)
            if recente:
                self.stdout.write(
                    f'{nomes[sigla]}: esta busca já foi feita em {protecao.hora(recente.quando)}. '
                    'Use --forcar para repetir.'
                )
                continue

            impedimento = protecao.impedimento(sigla)
            if impedimento:
                falhas += 1
                self.stderr.write(f'{nomes[sigla]}: {impedimento}')
                continue

            robo = robo or scraper.HardwareScraper()
            protecao.esperar_vez(sigla)
            # Registra antes de acessar, para contar mesmo se o programa for interrompido.
            coleta = Coleta.objects.create(loja=sigla, termo=protecao.normalizar(item)[:200])
            try:
                resultados = getattr(robo, BUSCAS[sigla])(item)
            except scraper.LojaBloqueou as erro:
                falhas += 1
                coleta.situacao, coleta.motivo = 'bloqueada', str(erro)
                coleta.save()
                self.stderr.write(f'{nomes[sigla]}: {protecao.impedimento(sigla)}')
                continue
            except TimeoutException:
                coleta.situacao = 'vazia'
                coleta.save()
                self.stdout.write(
                    f'{nomes[sigla]}: nenhum produto encontrado. Se a loja tiver esse item, a página dela pode ter mudado.'
                )
                continue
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
            coleta.situacao = 'ok'
            coleta.save()
            pecas = sum(p.categoria == 'PECA' for p in produtos)
            self.stdout.write(f'{nomes[sigla]}: {len(produtos)} produtos gravados, {pecas} deles peças avulsas')

        if falhas == len(loja):
            raise CommandError('Nenhuma loja pôde ser consultada.')
