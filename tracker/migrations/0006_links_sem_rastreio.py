from django.db import migrations


def remover_rastreio(apps, schema_editor):
    """O trecho depois do "#" muda a cada busca e fazia o mesmo anúncio se repetir."""
    Produto = apps.get_model('tracker', 'Produto')
    for produto in Produto.objects.filter(link__contains='#'):
        produto.link = produto.link.split('#')[0]
        produto.save(update_fields=['link'])


class Migration(migrations.Migration):

    dependencies = [
        ('tracker', '0005_produto_categoria'),
    ]

    operations = [
        migrations.RunPython(remover_rastreio, migrations.RunPython.noop),
    ]
