from selenium.webdriver.support import expected_conditions as EC
from webdriver_manager.firefox import GeckoDriverManager
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.firefox.service import Service
from selenium.webdriver.firefox.options import Options
from selenium.webdriver.common.by import By
from selenium.common.exceptions import TimeoutException
from urllib.parse import quote, unquote
from selenium import webdriver
from typing import NotRequired, TypedDict
import pandas as pd
import numpy as np
import unicodedata
import json
import time
import re

from impostos import ICMS_MERCADO_LIVRE, com_imposto, cotacao_dolar

class Produto(TypedDict):
    nome: str
    preco_original: float
    preco_atual: float
    loja: str
    link: str
    imagem: str
    importado: NotRequired[bool]
    imposto: NotRequired[float]
    frete_a_conferir: NotRequired[bool]

class LojaBloqueou(Exception):
    """A loja recusou o acesso: erro, captcha ou exigência de login."""


class HardwareScraper:
    def __init__(self) -> None:
        self.options = Options() #remover interface gráfica após uso teste
        self.options.set_preference("dom.webdriver.enabled", False)
        self.options.set_preference('useAutomationExtension', False)
        self.options.set_preference("general.useragent.override", "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:123.0) Gecko/20100101 Firefox/123.0")
        self.options.add_argument("-private")
        self.options.add_argument("--disable-blink-features=AutomationControlled")
        self.options.add_argument("--width=1920")
        self.options.add_argument("--height=1080")
        
        self.service = Service(GeckoDriverManager().install())

    def _iniciar_driver(self) -> webdriver:
        """Inicializa e retorna uma nova instância do WebDriver Firefox configurada."""
        return webdriver.Firefox(options = self.options ,service = self.service)

    def _motivo_bloqueio(self, driver) -> str | None:
        """Diz se a página aberta é um bloqueio da loja, e não uma busca vazia."""
        status = driver.execute_script("return performance.getEntriesByType('navigation')[0]?.responseStatus")
        if status in (401, 403, 429, 503):
            return f"a loja respondeu com erro {status}"

        endereco = driver.current_url.lower()
        corpo = driver.find_elements(By.TAG_NAME, "body")
        texto = f"{driver.title}\n{corpo[0].text if corpo else ''}".lower()
        if re.search(r"captcha|/punish|/challenge", endereco) or re.search(
            r"captcha|não sou um robô|not a robot|just a moment|um momento…|unusual traffic|tráfego incomum", texto
        ):
            return "a loja pediu uma verificação contra robôs"
        if re.search(r"/login|/signin|account-verification", endereco) or re.search(
            r"login necessário|faça login para continuar", texto
        ):
            return "a loja exigiu login"
        if re.search(r"erro 403|access denied|acesso negado", texto):
            return "a loja negou o acesso"
        return None

    def _esperar(self, driver, condicao, segundos: int = 10) -> None:
        """Espera a lista de produtos e, se ela não vier, verifica se foi bloqueio."""
        try:
            WebDriverWait(driver, segundos).until(condicao)
        except TimeoutException:
            motivo = self._motivo_bloqueio(driver)
            if motivo:
                raise LojaBloqueou(motivo) from None
            raise

    def _normalizar(self, texto: str) -> str:
        """Remove acentos e converte a string para minúsculas."""
        nfkd = unicodedata.normalize('NFKD', texto.lower())
        return "".join([c for c in nfkd if not unicodedata.combining(c)])

    def _limpar_preco(self, texto:str) -> float:
        """Converte strings de preço (ex: 'R$ 1.200,50') para float (1200.50)."""
        if not texto or "Consultar" in texto:
            return 0.0
        try:
            apenas_numeros = re.sub(r'[^0-9,.]', '', texto)
            
            if ',' in apenas_numeros and '.' in apenas_numeros:
                apenas_numeros = apenas_numeros.replace('.', '').replace(',', '.')
            elif ',' in apenas_numeros:
                apenas_numeros = apenas_numeros.replace(',', '.')
            elif re.fullmatch(r'\d{1,3}(\.\d{3})+', apenas_numeros):
                apenas_numeros = apenas_numeros.replace('.', '')
                
            return float(apenas_numeros)
        except:
            return 0.0

    def processar_resultados(self, resultados_brutos: list[Produto], item_busca: str) -> list[Produto]:
        """
        Recebe a lista bruta, aplica a lógica de relevância ponderada,
        calcula o score de desconto e ordena os resultados.
        """
        if not resultados_brutos:
            return []
            
        df = pd.DataFrame(resultados_brutos)
        # O trecho depois do "#" é só rastreio e muda a cada busca.
        df['link'] = df['link'].str.split('#').str[0]
        df = df.drop_duplicates(subset='link')
        palavras_busca = self._normalizar(item_busca).split()

        def padrao_modelo(termo):
            """Aceita '5600 x' para '5600x', mas não '5600xt' nem '15600x'."""
            partes = re.findall(r'\d+|[^\W\d]+|[\W_]+', termo)
            inicio = r'(?<!\d)' if termo[0].isdigit() else ''
            fim = r'(?!\d)' if termo[-1].isdigit() else r'(?![a-z])'
            return inicio + r'\s*'.join(re.escape(parte) for parte in partes) + fim

        def busca_relevante(nome_produto):
            nome_norm = self._normalizar(nome_produto)
            score = 0
            
            for p in palavras_busca:
                if any(c.isdigit() for c in p):
                    # Termos com número identificam o modelo, então são obrigatórios.
                    if not re.search(padrao_modelo(p), nome_norm):
                        return 0
                    score += 5
                else:
                    if p in nome_norm:
                        score += 1
            return score

        df['relevancia'] = df['nome'].apply(busca_relevante)
        
        df = df[df['relevancia'] > 0]
        
        if df.empty:
            return []

        df['preco_atual'] = pd.to_numeric(df['preco_atual'], errors='coerce')
        df['preco_original'] = pd.to_numeric(df['preco_original'], errors='coerce').fillna(df['preco_atual'])
        
        economia = df['preco_original'] - df['preco_atual']
        pct_desconto = (economia / df['preco_original'])
        economia_log = np.log10(economia.clip(lower=0) + 1) / 5
        
        df['score'] = ((pct_desconto * 0.6) + (economia_log * 0.4)) * 100
        df['score'] = df['score'].clip(0, 100).round(2)
        
        df = df.sort_values(by=['relevancia', 'score'], ascending=[False, False])
        
        return df.to_dict('records')

    def scraping_mercadolivre(self, item: str) -> list[Produto]:
        """Realiza busca no Mercado Livre, extrai dados básicos e processa relevância."""
        busca = quote(item)
        url = f"https://lista.mercadolivre.com.br/{busca}"
        driver = self._iniciar_driver()

        resultados = []

        try:
            driver.get(url)
            self._esperar(driver, EC.presence_of_element_located((By.CLASS_NAME, "ui-search-result__wrapper")))
            
            anuncios = driver.find_elements(By.CLASS_NAME, "ui-search-result__wrapper")

            # Só consulta o dólar se houver anúncio internacional, marcado com "cbt".
            dolar = None
            if driver.find_elements(By.CLASS_NAME, "poly-component__cbt"):
                try:
                    dolar = cotacao_dolar()
                except Exception:
                    pass

            for anuncio in anuncios:
                try:
                    nome = anuncio.find_element(By.CLASS_NAME, "poly-component__title").text
                    
                    container_preco = anuncio.find_element(By.CLASS_NAME, "poly-component__price")
                    labels = container_preco.find_elements(By.CSS_SELECTOR, "[aria-label]")
                    
                    preco_atual = 0.0
                    preco_original = 0.0
                    
                    for label in labels:
                        texto = label.get_attribute("aria-label") or ""
                        valor = 0.0
                        
                        match = re.search(r'([\d.]+)\s*reais(?:\s*com\s*(\d+))?', texto)
                        if match:
                            reais = match.group(1).replace('.', '')
                            centavos = (match.group(2) or "0").zfill(2)
                            valor = float(f"{reais}.{centavos}")
                        
                        if valor > 0:
                            if "Agora" in texto or ("Antes" not in texto and preco_atual == 0.0):
                                preco_atual = valor
                            elif "Antes" in texto:
                                preco_original = valor
                    
                    if preco_original == 0.0:
                        preco_original = preco_atual

                    # A busca mostra os importados sem imposto e sem avisar.
                    imposto = 0.0
                    importado = bool(anuncio.find_elements(By.CLASS_NAME, "poly-component__cbt"))
                    if importado:
                        if not dolar:
                            continue
                        sem_imposto = preco_atual
                        preco_atual = com_imposto(preco_atual, dolar, ICMS_MERCADO_LIVRE)
                        preco_original = com_imposto(preco_original, dolar, ICMS_MERCADO_LIVRE)
                        imposto = round(preco_atual - sem_imposto, 2)

                    # "1 opção de compra" não diz frete, vendedor nem origem.
                    texto_cartao = anuncio.text.lower()
                    sem_detalhes = importado or re.search(r'opç(ão|ões) de compra', texto_cartao)
                    frete_a_conferir = bool(sem_detalhes) and 'grátis' not in texto_cartao
                            
                    if preco_atual > 0:
                        resultados.append({
                            'nome': nome,
                            'preco_original': preco_original,
                            'preco_atual': preco_atual,
                            'loja': 'ML',
                            'link': anuncio.find_element(By.CLASS_NAME, "poly-component__title").get_attribute("href"),
                            'imagem': anuncio.find_element(By.TAG_NAME, "img").get_attribute("src"),
                            'importado': importado,
                            'imposto': imposto,
                            'frete_a_conferir': frete_a_conferir
                        })
                except Exception:
                    continue
            
            return self.processar_resultados(resultados, item)

        finally:
            driver.quit()

    def scraping_kabum(self, item: str) -> list[Produto]:
        """Realiza busca no KaBuM, extrai dados básicos e processa relevância."""
        busca = quote(item)
        url = f"https://www.kabum.com.br/busca/{busca}"
        driver = self._iniciar_driver()

        resultados = []

        try:
            driver.get(url)
            self._esperar(driver, EC.presence_of_element_located((By.CSS_SELECTOR, 'main a[href^="/produto/"]')))
            
            driver.execute_script("window.scrollTo(0, 500);")
            time.sleep(2)

            anuncios = driver.find_elements(By.CSS_SELECTOR, 'main a[href^="/produto/"]')

            for anuncio in anuncios:
                try:
                    nome = anuncio.find_element(By.CSS_SELECTOR, "span.line-clamp-2").text

                    # O primeiro span traz só "R$"; o valor vem no seguinte.
                    precos = anuncio.find_elements(By.CSS_SELECTOR, "span.text-base.font-semibold")
                    preco_atual = next((v for v in (self._limpar_preco(p.text) for p in precos) if v > 0), 0.0)
                    tags_old = anuncio.find_elements(By.CSS_SELECTOR, "span.line-through")
                    texto_old = tags_old[0].text.strip() if tags_old else ""
                    preco_original = self._limpar_preco(texto_old) if texto_old else preco_atual

                    if preco_atual > 0:
                        resultados.append({
                            'nome': nome,
                            'preco_original': preco_original,
                            'preco_atual': preco_atual,
                            'loja': 'KB',
                            'link': anuncio.get_attribute("href"),
                            'imagem': anuncio.find_element(By.CSS_SELECTOR, "img").get_attribute("src")
                        })
                except Exception:
                    continue

            return self.processar_resultados(resultados, item)

        finally:
            driver.quit()

    def scraping_terabyte(self, item: str) -> list[Produto]:
        """Realiza busca na Terabyte, extrai dados básicos e processa relevância."""
        busca = quote(item)
        url = f"https://www.terabyteshop.com.br/busca?str={busca}"
        driver = self._iniciar_driver()

        resultados = []

        try:
            driver.get(url)
            self._esperar(driver, EC.presence_of_element_located((By.CLASS_NAME, "product-item")))

            driver.execute_script("window.scrollTo(0, 800);")
            time.sleep(2)

            anuncios = driver.find_elements(By.CLASS_NAME, "product-item")

            for anuncio in anuncios:
                try:
                    nome = anuncio.find_element(By.CLASS_NAME, "product-item__name").text

                    preco_atual = self._limpar_preco(anuncio.find_element(By.CLASS_NAME, "product-item__new-price").text)
                    tags_old = anuncio.find_elements(By.CLASS_NAME, "product-item__old-price")
                    texto_old = tags_old[0].text.strip() if tags_old else ""
                    preco_original = self._limpar_preco(texto_old) if texto_old else preco_atual

                    if preco_atual > 0:
                        resultados.append({
                            'nome': nome,
                            'preco_original': preco_original,
                            'preco_atual': preco_atual,
                            'loja': 'TB',
                            'link': anuncio.find_element(By.CLASS_NAME, "product-item__image").get_attribute("href"),
                            'imagem': anuncio.find_element(By.TAG_NAME, "img").get_attribute("src")
                        })
                except Exception:
                    continue

            return self.processar_resultados(resultados, item)

        finally:
            driver.quit()

    def scraping_pichau(self, item: str) -> list[Produto]:
        """Realiza busca na Pichau, extrai dados básicos e processa relevância."""
        busca = quote(item)
        url = f"https://www.pichau.com.br/search?q={busca}"
        driver = self._iniciar_driver()

        resultados = []

        try:
            driver.get(url)
            self._esperar(driver, EC.presence_of_element_located((By.CSS_SELECTOR, 'a[data-cy="list-product"]')))

            anuncios = driver.find_elements(By.CSS_SELECTOR, 'a[data-cy="list-product"]')

            for anuncio in anuncios:
                try:
                    nome = anuncio.find_element(By.CSS_SELECTOR, "h2").text

                    # O início das classes é gerado pelo site; só o final é estável.
                    preco_atual = self._limpar_preco(anuncio.find_element(By.CSS_SELECTOR, 'div[class$="-price_vista"]').text)
                    tags_old = anuncio.find_elements(By.CSS_SELECTOR, '[class*="price_from"] span')
                    preco_original = self._limpar_preco(tags_old[0].text) if tags_old else preco_atual

                    if preco_atual > 0:
                        resultados.append({
                            'nome': nome,
                            'preco_original': preco_original,
                            'preco_atual': preco_atual,
                            'loja': 'PC',
                            'link': anuncio.get_attribute("href"),
                            'imagem': anuncio.find_element(By.CSS_SELECTOR, "img").get_attribute("src")
                        })
                except Exception:
                    continue

            return self.processar_resultados(resultados, item)

        finally:
            driver.quit()

    def scraping_amazon(self, item: str) -> list[Produto]:
        """Realiza busca na Amazon, extrai dados básicos e processa relevância."""
        busca = quote(item)
        url = f"https://www.amazon.com.br/s?k={busca}"
        driver = self._iniciar_driver()

        resultados = []

        def ler_preco(anuncio, seletor):
            # Esses textos ficam fora da tela, então .text viria vazio.
            tags = anuncio.find_elements(By.CSS_SELECTOR, f'[data-cy="price-recipe"] {seletor} .a-offscreen')
            return self._limpar_preco(tags[0].get_attribute("textContent")) if tags else 0.0

        try:
            driver.get(url)
            self._esperar(driver, EC.presence_of_element_located((By.CSS_SELECTOR, 'div[data-component-type="s-search-result"]')))

            anuncios = driver.find_elements(By.CSS_SELECTOR, 'div[data-component-type="s-search-result"]')

            for anuncio in anuncios:
                try:
                    nome = anuncio.find_element(By.CSS_SELECTOR, '[data-cy="title-recipe"] h2').text

                    preco_atual = ler_preco(anuncio, '.a-price[data-a-size="xl"]')
                    preco_original = ler_preco(anuncio, '.a-price[data-a-strike="true"]')
                    parcela = ler_preco(anuncio, '.a-price[data-a-size="b"]:not([data-a-strike])')

                    # O preço riscado às vezes é só o total parcelado, não um desconto.
                    if parcela > 0:
                        vezes = round(preco_original / parcela)
                        if abs(preco_original - vezes * parcela) <= 0.01 * vezes:
                            preco_original = 0.0

                    if preco_atual > 0:
                        resultados.append({
                            'nome': nome,
                            'preco_original': preco_original or preco_atual,
                            'preco_atual': preco_atual,
                            'loja': 'AM',
                            'link': f"https://www.amazon.com.br/dp/{anuncio.get_attribute('data-asin')}",
                            'imagem': anuncio.find_element(By.CSS_SELECTOR, "img").get_attribute("src")
                        })
                except Exception:
                    continue

            return self.processar_resultados(resultados, item)

        finally:
            driver.quit()

    def _ler_aliexpress(self, driver, url: str) -> list[dict]:
        """Abre uma busca e devolve os itens do JSON que vem na própria página."""
        marcador = '"itemList":{"content":'
        driver.get(url)
        self._esperar(driver, lambda d: marcador in d.page_source, 15)
        pagina = driver.page_source
        itens, _ = json.JSONDecoder().raw_decode(pagina, pagina.index(marcador) + len(marcador))
        return itens

    def scraping_aliexpress(self, item: str) -> list[Produto]:
        """Realiza busca no AliExpress e soma o imposto estimado aos importados."""
        busca = quote("-".join(item.split()))
        url = f"https://pt.aliexpress.com/w/wholesale-{busca}.html"
        dolar = cotacao_dolar()
        driver = self._iniciar_driver()

        resultados = []

        try:
            itens = self._ler_aliexpress(driver, url)
            time.sleep(5)
            try:
                # Os produtos já no Brasil quase não aparecem na busca geral.
                itens += self._ler_aliexpress(driver, f"{url}?shipFromCountry=BR")
            except TimeoutException:
                pass

            for anuncio in itens:
                try:
                    nome = anuncio['title']['displayTitle']
                    venda = anuncio['prices']['salePrice']
                    if venda['currencyCode'] != 'BRL':
                        continue

                    # Com vários modelos no título, o preço é o do mais barato deles.
                    modelos = re.findall(r'(?<!\d)([2-9]0[5-9]0|16[1-6]0)(?!\d)\s*(ti\b|super\b)?', nome.lower())
                    if len(set(modelos)) > 1:
                        continue
                    if re.search(r'\busad[ao]s?\b(?! para)', nome.lower()):
                        continue

                    preco = float(venda['minPrice'])
                    envio = json.loads(unquote(anuncio['trace']['pdpParams']['pdp_cdi']))
                    importado = envio['shipFrom'] != 'BR'
                    selos = [s.get('sellingPointTagId') for s in anuncio.get('sellingPoints') or []]
                    preco_atual = com_imposto(preco, dolar) if importado else preco

                    if preco > 0:
                        resultados.append({
                            'nome': nome,
                            'preco_original': preco_atual,
                            'preco_atual': preco_atual,
                            'loja': 'AE',
                            'link': f"https://pt.aliexpress.com/item/{anuncio['productId']}.html",
                            'imagem': f"https:{anuncio['image']['imgUrl']}_480x480q75.jpg_.avif",
                            'importado': importado,
                            'imposto': round(preco_atual - preco, 2),
                            # Este selo é o "Frete grátis"; o valor do frete só aparece no anúncio.
                            'frete_a_conferir': 'm0000376' not in selos
                        })
                except Exception:
                    continue

            return self.processar_resultados(resultados, item)

        finally:
            driver.quit()
