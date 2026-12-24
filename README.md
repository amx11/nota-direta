# Nota Direta

Aplicativo Android para emitir nota fiscal de serviço (NFS-e) de MEI, de empresas
do Simples Nacional e de empresas do Lucro Presumido, ligado direto à API do Sistema Nacional NFS-e (Sefin Nacional),
sem intermediário e sem custo por nota. "Nota Direta" é nome de trabalho.

**Abrir no navegador (demonstração):** https://amx11.github.io/nota-direta/

Na demonstração o programa inteiro roda no navegador, mas o envio ao governo é
simulado e nada fica guardado ao fechar a página: de uma página da web não há
como apresentar o certificado digital ao servidor do governo. Para emitir de
verdade, use o aplicativo Android, em **Releases** deste repositório.

| Nova nota | Resumo (Lucro Presumido) | Resultado | Minha empresa |
|---|---|---|---|
| ![Nova nota](docs/telas/1-nota.png) | ![Resumo](docs/telas/2-resumo.png) | ![Resultado](docs/telas/3-resultado.png) | ![Empresa](docs/telas/4-empresa.png) |

No computador ou no tablet deitado, o menu vai para a lateral:

![Tela larga](docs/telas/5-computador.png)

As telas foram capturadas na demonstração do navegador, em que o envio ao governo é simulado.

## O que faz

- Nota em três passos: para quem, o que foi feito, quanto. A classificação fiscal
  (NBS, tipo de operação, IBS/CBS) sai das tabelas oficiais.
- Calcula a alíquota efetiva do Simples (LC 123/2006, Anexos III, IV e V) e
  acompanha o limite anual do MEI.
- No Lucro Presumido, leva na nota o PIS e a COFINS de apuração própria, as
  retenções (ISS, IRRF, CSLL, INSS, PIS/COFINS) e o percentual aproximado de
  tributos; a estimativa não inclui o adicional de 10% do IRPJ.
- Gera o PDF da nota no modelo oficial (NT 008 v1.03.01) e envia ao cliente pelo
  compartilhamento do Android (WhatsApp, e-mail).
- Cancela nota e trata envio sem resposta sem emitir em dobro.
- Explica as recusas do governo e diz onde corrigir.

## O que o usuário precisa ter

- Celular Android 7 ou mais novo, de 64 bits.
- Certificado digital ICP-Brasil A1 (arquivo .pfx): e-CNPJ da empresa; para MEI
  serve o e-CPF do titular. A API do governo não aceita outro meio.
- CNPJ de MEI, de optante do Simples Nacional ou de empresa do Lucro Presumido.

## Como está organizado

| Pasta ou arquivo | Função |
|---|---|
| `notadireta/` | núcleo em Python, igual no celular e no computador |
| `notadireta/dps.py` | dados da nota, conferência das regras e XML da DPS (leiaute 1.02) |
| `notadireta/xmlu.py`, `assinatura.py` | XML canônico em Python puro e assinatura digital |
| `notadireta/sefin.py` | chamadas à API do governo |
| `notadireta/emissao.py` | fluxo: numerar, assinar, enviar, tratar recusa e falta de resposta |
| `notadireta/simples.py` | alíquota efetiva do Simples |
| `notadireta/presumido.py` | percentuais do Lucro Presumido para a estimativa de tributos |
| `notadireta/danfse.py` | PDF da nota |
| `notadireta/ponte.py` | porta única que a tela do aplicativo chama |
| `android/` | projeto Android: tela em WebView (`assets/tela`) e Python embarcado (Chaquopy) |
| `notadireta/gui/` | versão para computador (PySide6): `pythonw -m notadireta` |
| `web/`, `ferramentas/publicar_web.py` | versão do navegador (Pyodide) e o script que monta o site do ramo `gh-pages` |
| `ferramentas/servidor_tela.py` | abre a tela do aplicativo no navegador do computador, com governo simulado |
| `ferramentas/atualizar_oficial.py` | avisa quando o governo publica documento técnico novo |

## Compilar o APK

No PowerShell, com JDK 17, Android SDK e Python 3.13:

    $env:JAVA_HOME = '...jdk-17...'
    $env:NOTADIRETA_PYTHON = '...python 3.13...\python.exe'
    Set-Location -LiteralPath '...\nota-direta\android'
    .\gradlew.bat assembleRelease

Depois `zipalign -P 16 4` e `apksigner sign` com a chave `android/nota-direta.keystore`
(a chave e a senha ficam fora do repositório).

## Testes

    python -m pytest

## Fontes

Tudo em `docs/oficial`, baixado de gov.br/nfse (Biblioteca > Documentação técnica)
em 23/12/2026: esquemas XSD v1.02 (08/12/2026), Anexos I, II, A, B, VII e VIII,
manuais das APIs e notas técnicas 008, 009 e 011. As especificações OpenAPI
(`docs/oficial/open-nfse-*`) vêm do projeto aberto Fm-s/open-nfse, licença MIT
(`docs/oficial/LICENCA-open-nfse.txt`).

Os testes usam como referência uma NFS-e real publicada naquele projeto. Ela não
fica neste repositório: é baixada na primeira execução dos testes, de uma revisão
fixa, e conferida pelo resumo SHA-256.

## Situação da validação

- Conferido por referência independente: a assinatura (contra uma NFS-e real aceita
  pelo governo), o XML (contra os esquemas XSD oficiais), as tabelas do Simples
  (contra o texto da lei) e o CNPJ alfanumérico (exemplo da Receita).
- Conferido em emulador Android 17 com página de memória de 16 KB: abertura, cofre
  do certificado, assinatura, conferência do formato, PDF e o envio até a resposta
  do servidor de testes do governo, que recusou o certificado de teste, como esperado.
- Ainda não feito: nota aceita pelo governo, que exige um certificado digital
  verdadeiro; e teste em celular físico.
- O governo marcou para 24/12/2026 campos novos para o Simples Nacional (Release 4
  da NT 009). O programa já os monta, desligados; ligar em Empresa > opções
  técnicas quando o esquema novo for publicado e conferido.
