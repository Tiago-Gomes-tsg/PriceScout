from django import forms

from .models import Produto


class FiltroForm(forms.Form):
    ORDENS = [('preco', 'Menor preço'), ('desconto', 'Maior desconto'), ('recentes', 'Mais recentes')]
    PERIODOS = [('7', 'Últimos 7 dias'), ('30', 'Últimos 30 dias'), ('tudo', 'Desde o início')]
    PADRAO = {'q': '', 'loja': [], 'categoria': 'PECA', 'dias': '7', 'ordem': 'preco', 'nacional': False}

    q = forms.CharField(label='Produto', required=False)
    loja = forms.MultipleChoiceField(
        label='Lojas', required=False, choices=Produto.LOJAS_CHOICES, widget=forms.CheckboxSelectMultiple,
    )
    categoria = forms.ChoiceField(
        label='Categoria', required=False, choices=[*Produto.CATEGORIAS_CHOICES, ('todas', 'Todas')],
    )
    dias = forms.ChoiceField(label='Visto', required=False, choices=PERIODOS)
    ordem = forms.ChoiceField(label='Ordenar por', required=False, choices=ORDENS)

    nacional = forms.BooleanField(label='Esconder importados', required=False)

    @classmethod
    def valores(cls, dados):
        """Lê os filtros da URL; o que faltar ou for inválido fica no padrão."""
        form = cls(dados)
        form.is_valid()
        return {campo: form.cleaned_data.get(campo) or padrao for campo, padrao in cls.PADRAO.items()}
