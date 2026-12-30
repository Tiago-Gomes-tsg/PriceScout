from django.contrib import admin

from .models import Produto


@admin.register(Produto)
class ProdutoAdmin(admin.ModelAdmin):
    list_display = ['nome', 'categoria', 'loja', 'preco_atual', 'preco_original', 'score', 'data_coleta']
    list_filter = ['categoria', 'loja', 'importado', 'data_coleta']
    search_fields = ['nome']
