"""Serviço de emissão por procuração.

Quem não tem certificado digital concede, no Portal de Serviços da Receita
Federal, uma procuração para o serviço da NFS-e em nome da empresa que opera
este servidor. A partir daí o aplicativo manda a nota sem assinatura, e este
servidor confere, assina com o certificado da procuradora e envia ao governo.

Base oficial: regra E0718 do Anexo I (representação por procuração) e o item
11 do Guia do Emissor Público Nacional Web, versão 1.4.
"""
