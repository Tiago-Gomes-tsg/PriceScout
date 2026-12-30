from django.contrib import admin

from .models import Coleta, Produto


@admin.register(Produto)
class ProdutoAdmin(admin.ModelAdmin):
    list_display = ['nome', 'categoria', 'loja', 'preco_atual', 'preco_original', 'score', 'data_coleta']
    list_filter = ['categoria', 'loja', 'importado', 'data_coleta']
    search_fields = ['nome']


@admin.register(Coleta)
class ColetaAdmin(admin.ModelAdmin):
    list_display = ['quando', 'loja', 'termo', 'situacao', 'motivo']
    list_filter = ['loja', 'situacao']
