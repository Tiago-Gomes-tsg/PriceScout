"""Mantém o acesso às lojas leve, para não sobrecarregá-las nem ser bloqueado."""
import time
from datetime import timedelta

from django.utils import timezone

from .models import Coleta, Produto

REAPROVEITA = timedelta(hours=6)
INTERVALO = timedelta(seconds=60)
LIMITE_DIARIO = 20
PAUSA = timedelta(hours=24)


def normalizar(termo):
    return ' '.join(termo.lower().split())


def hora(momento):
    return f'{timezone.localtime(momento):%d/%m às %H:%M}'


def pausas():
    """Lojas que bloquearam o programa há pouco, com o fim da pausa."""
    nomes = dict(Produto.LOJAS_CHOICES)
    recentes = Coleta.objects.filter(situacao='bloqueada', quando__gt=timezone.now() - PAUSA).order_by('quando')
    # A mais recente de cada loja prevalece.
    return {
        c.loja: {'nome': nomes[c.loja], 'ate': c.quando + PAUSA, 'motivo': c.motivo} for c in recentes
    }


def impedimento(loja):
    """Motivo para não acessar a loja agora, ou None."""
    pausa = pausas().get(loja)
    if pausa:
        return f'em pausa até {hora(pausa["ate"])}, porque {pausa["motivo"]}'
    if Coleta.objects.filter(loja=loja, quando__gt=timezone.now() - timedelta(days=1)).count() >= LIMITE_DIARIO:
        return f'já chegou ao limite de {LIMITE_DIARIO} buscas em 24 horas'
    return None


def busca_recente(loja, termo):
    return Coleta.objects.filter(
        loja=loja, termo=normalizar(termo), situacao__in=['ok', 'vazia'], quando__gt=timezone.now() - REAPROVEITA,
    ).order_by('-quando').first()


def esperar_vez(loja):
    """Garante um intervalo entre dois acessos à mesma loja."""
    ultima = Coleta.objects.filter(loja=loja).order_by('-quando').first()
    if ultima:
        falta = (ultima.quando + INTERVALO - timezone.now()).total_seconds()
        if falta > 0:
            time.sleep(falta)
