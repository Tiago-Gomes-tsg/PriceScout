from django.db import models

class Produto(models.Model):
    LOJAS_CHOICES = [
        ('ML', 'Mercado Livre'),
        ('KB', 'KaBuM'),
        ('TB', 'Terabyte'),
        ('PC', 'Pichau'),
        ('AM', 'Amazon'),
        ('AE', 'AliExpress'),
    ]

    CATEGORIAS_CHOICES = [
        ('PECA', 'Peça avulsa'),
        ('PC', 'PC montado'),
        ('NOTEBOOK', 'Notebook'),
        ('ACESSORIO', 'Acessório'),
    ]

    nome = models.CharField(max_length=500)
    categoria = models.CharField(max_length=10, choices=CATEGORIAS_CHOICES, default='PECA')
    preco_atual = models.DecimalField(max_digits=10, decimal_places=2)
    preco_original = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    # Nos importados, preco_atual já inclui este imposto estimado.
    importado = models.BooleanField(default=False)
    imposto = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    # A busca avisou que o frete não é grátis, sem dizer o valor.
    frete_a_conferir = models.BooleanField(default=False)
    loja = models.CharField(max_length=50, choices=LOJAS_CHOICES)
    link = models.URLField(max_length=1000)
    imagem = models.URLField(max_length=1000, null=True, blank=True)
    score = models.FloatField(default=0.0)
    data_coleta = models.DateTimeField(auto_now_add=True)

    @property
    def desconto(self):
        """Desconto em % inteiro, ou 0 quando não há."""
        if not self.preco_original or self.preco_original <= self.preco_atual:
            return 0
        return round((1 - self.preco_atual / self.preco_original) * 100)

    def __str__(self):
        return f"{self.nome} - {self.loja}"

    class Meta:
        ordering = ['-data_coleta', '-score']