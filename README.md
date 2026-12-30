# PriceScout 🔍

Compara preços de hardware em seis lojas, guarda o histórico e mostra tudo em um painel web.

O PriceScout abre as lojas com um navegador automatizado, lê os anúncios, separa a peça avulsa de PCs montados, notebooks e acessórios, e grava cada coleta em um banco local.

![Lista de ofertas do PriceScout, com o menor preço em destaque](docs/prints/ofertas.png)

## O que ele faz

- **Busca em seis lojas:** Mercado Livre, KaBuM, Terabyte, Pichau, Amazon e AliExpress.
- **Compara o que é comparável:** exige o número do modelo no nome, classifica cada anúncio e remove repetidos.
- **Estima o imposto dos importados:** soma o imposto de importação e o ICMS aos anúncios internacionais do Mercado Livre e do AliExpress, com o dólar do Banco Central. Sem frete grátis, o anúncio não disputa o menor preço.
- **Guarda o histórico:** cada busca cria novos registros, e o painel mostra a variação em um gráfico.
- **Acessa as lojas com moderação:** reaproveita buscas recentes, espera entre acessos e pausa por 24 horas a loja que recusar o programa.

| Histórico de preços | No celular |
|---|---|
| ![Gráfico e tabela com o histórico de um anúncio](docs/prints/historico.png) | ![Lista de ofertas em uma tela de celular](docs/prints/celular.png) |

## Tecnologias

| Parte | Ferramentas |
|---|---|
| Web | Python 3.12+, Django 6 e Bootstrap 5 |
| Coleta | Selenium com Firefox |
| Dados | Pandas, NumPy e SQLite |
| Gráficos | Plotly |

## Como usar

É preciso ter Python 3.12 ou mais novo e o Firefox instalado.

```bash
git clone https://github.com/Tiago-Gomes-tsg/PriceScout.git
cd PriceScout
pip install -r requirements.txt
python manage.py migrate
python manage.py buscar_precos "rtx 4060"
python manage.py runserver
```

Depois, abra http://127.0.0.1:8000.

Para buscar só em algumas lojas, use as siglas ML, KB, TB, PC, AM e AE:

```bash
python manage.py buscar_precos "rtx 4060" --loja KB TB
```

A mesma busca só volta à loja depois de 6 horas. Para repetir antes, use `--forcar`.

### Configuração

- **Chave do Django:** copie `.env.example` para `.env` e defina a `SECRET_KEY`. Sem ela, o programa cria uma chave temporária a cada início.
- **Admin:** crie um usuário com `python manage.py createsuperuser` e abra `/admin`.
- **Fotos dos produtos:** ficam em `media/fotos`. O botão "Limpar fotos", no fim do painel, apaga todas.
- **Limites de acesso:** ficam em `tracker/protecao.py`.
- **Alíquotas de importação:** ficam em `impostos.py`.

## Testes

```bash
python manage.py test
```

Os testes usam lojas simuladas e não acessam a internet.

## Limites conhecidos

- As lojas mudam as páginas com frequência, e a coleta pode precisar de ajustes.
- As categorias foram conferidas com buscas de placas de vídeo. Outras peças podem ser classificadas errado.
- O imposto é uma estimativa. O frete não entra no preço de nenhuma loja.

Projeto pessoal, para estudo e portfólio, sem ligação com as lojas citadas.

## Licença

[MIT](LICENSE)
