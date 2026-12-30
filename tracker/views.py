from datetime import timedelta

import plotly.graph_objects as go
from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import F, FloatField, Max
from django.db.models.functions import Cast
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import fotos, protecao
from .forms import FiltroForm
from .models import Produto

ORDENACAO = {
    # Sem o frete, o preço não é comparável: esses anúncios vão para o fim.
    'preco': ['frete_a_conferir', 'preco_atual', 'pk'],
    'desconto': [F('fracao').asc(nulls_last=True), 'preco_atual'],
    'recentes': ['-data_coleta', 'preco_atual'],
}


def ofertas(filtros):
    """Coleta mais recente de cada anúncio, já filtrada e ordenada."""
    ultimas = Produto.objects.order_by().values('link').annotate(ultima=Max('pk')).values('ultima')
    produtos = Produto.objects.filter(pk__in=ultimas)

    for palavra in filtros['q'].split():
        produtos = produtos.filter(nome__icontains=palavra)
    if filtros['loja']:
        produtos = produtos.filter(loja__in=filtros['loja'])
    if filtros['categoria'] != 'todas':
        produtos = produtos.filter(categoria=filtros['categoria'])
    if filtros['nacional']:
        produtos = produtos.filter(importado=False)
    if filtros['dias'] != 'tudo':
        produtos = produtos.filter(data_coleta__gte=timezone.now() - timedelta(days=int(filtros['dias'])))

    # Quanto menor a fração do preço original, maior o desconto.
    fracao = Cast('preco_atual', FloatField()) / Cast('preco_original', FloatField())
    return produtos.annotate(fracao=fracao).order_by(*ORDENACAO[filtros['ordem']])


def painel(request):
    filtros = FiltroForm.valores(request.GET)
    produtos = ofertas(filtros)
    pagina = Paginator(produtos, 30).get_page(request.GET.get('page'))

    parametros = request.GET.copy()
    parametros.pop('page', None)

    return render(request, 'tracker/painel.html', {
        'form': FiltroForm(initial=filtros),
        'pagina': pagina,
        # O frete pode custar mais que a peça, então sem ele não dá para dizer que é o menor.
        'melhor': produtos.filter(frete_a_conferir=False).order_by('preco_atual', 'pk').first(),
        'banco_vazio': not Produto.objects.exists(),
        'parametros': parametros.urlencode(),
        'pausas': protecao.pausas().values(),
        'espaco_fotos': fotos.espaco_ocupado(),
    })


def foto(request, pk):
    url = get_object_or_404(Produto, pk=pk).imagem
    if not fotos.permitida(url):
        raise Http404
    try:
        caminho = fotos.obter(url)
        # Lê tudo de uma vez: no Windows, um arquivo aberto não pode ser apagado.
        conteudo = caminho.read_bytes() if caminho else None
    except OSError:
        conteudo = None
    if conteudo is None:
        # Sem cópia local, o navegador tenta abrir a foto direto da loja.
        return redirect(url)
    resposta = HttpResponse(conteudo, content_type=fotos.TIPO_POR_EXTENSAO[caminho.suffix])
    resposta['Cache-Control'] = 'private, max-age=86400'
    return resposta


@require_POST
def limpar_fotos(request):
    if fotos.limpar():
        messages.success(request, 'Fotos apagadas. Elas são baixadas de novo quando aparecerem no painel.')
    else:
        messages.warning(request, 'Algumas fotos estavam em uso e não foram apagadas. Limpe de novo em instantes.')
    return redirect('painel')


def desenhar_grafico(coletas):
    precos = [float(c.preco_atual) for c in coletas]
    # A folga evita rótulos repetidos quando o preço quase não muda.
    folga = max((max(precos) - min(precos)) * 0.15, max(precos) * 0.02)
    centavos = max(precos) < 500
    poucos_dias = coletas[-1].data_coleta - coletas[0].data_coleta < timedelta(days=5)
    figura = go.Figure(go.Scatter(
        x=[timezone.localtime(c.data_coleta) for c in coletas],
        y=precos,
        mode='lines+markers',
        line={'color': '#1d4ed8', 'width': 2, 'shape': 'hv'},
        marker={'size': 8},
        hovertemplate='R$ %{y:,.2f}<br>%{x|%d/%m/%Y %H:%M}<extra></extra>',
    ))
    figura.update_layout(
        height=320, margin={'l': 8, 'r': 8, 't': 8, 'b': 8}, separators=',.',
        paper_bgcolor='white', plot_bgcolor='white', font={'color': '#4a5468', 'size': 13},
        xaxis={'tickformat': '%d/%m %H:%M' if poucos_dias else '%d/%m/%y', 'showgrid': False, 'automargin': True, 'nticks': 6},
        yaxis={
            'tickprefix': 'R$ ', 'tickformat': ',.2f' if centavos else ',.0f', 'gridcolor': '#e3e7ee',
            'automargin': True, 'nticks': 5, 'range': [min(precos) - folga, max(precos) + folga],
        },
    )
    return figura.to_html(full_html=False, include_plotlyjs='cdn', config={'displayModeBar': False})


def historico(request, pk):
    produto = get_object_or_404(Produto, pk=pk)
    coletas = list(Produto.objects.filter(link=produto.link).order_by('-pk'))

    return render(request, 'tracker/historico.html', {
        'produto': coletas[0],
        'coletas': coletas,
        'menor': min(coletas, key=lambda c: c.preco_atual),
        'grafico': desenhar_grafico(coletas[::-1]) if len(coletas) > 1 else '',
    })
