from datetime import timedelta

import plotly.graph_objects as go
from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import F, FloatField, Max
from django.db.models.functions import Cast
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import fotos
from .forms import FiltroForm
from .models import Produto

ORDENACAO = {
    'preco': ['preco_atual', 'pk'],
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
        'melhor': produtos.order_by('preco_atual', 'pk').first(),
        'banco_vazio': not Produto.objects.exists(),
        'parametros': parametros.urlencode(),
        'espaco_fotos': fotos.espaco_ocupado(),
    })


def foto(request, pk):
    caminho = fotos.obter(get_object_or_404(Produto, pk=pk).imagem)
    if not caminho:
        raise Http404
    resposta = FileResponse(caminho.open('rb'))
    resposta['Cache-Control'] = 'private, max-age=86400'
    return resposta


@require_POST
def limpar_fotos(request):
    fotos.limpar()
    messages.success(request, 'Fotos apagadas. Elas são baixadas de novo quando aparecerem no painel.')
    return redirect('painel')


def desenhar_grafico(coletas):
    figura = go.Figure(go.Scatter(
        x=[timezone.localtime(c.data_coleta) for c in coletas],
        y=[float(c.preco_atual) for c in coletas],
        mode='lines+markers',
        line={'color': '#1d4ed8', 'width': 2, 'shape': 'hv'},
        marker={'size': 8},
        hovertemplate='R$ %{y:,.2f}<br>%{x|%d/%m/%Y %H:%M}<extra></extra>',
    ))
    figura.update_layout(
        height=320, margin={'l': 8, 'r': 8, 't': 8, 'b': 8}, separators=',.',
        paper_bgcolor='white', plot_bgcolor='white', font={'color': '#4a5468', 'size': 13},
        xaxis={'tickformat': '%d/%m/%y', 'showgrid': False, 'automargin': True, 'nticks': 6},
        yaxis={'tickprefix': 'R$ ', 'tickformat': ',.0f', 'gridcolor': '#e3e7ee', 'automargin': True, 'nticks': 5},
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
