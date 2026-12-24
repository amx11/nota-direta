"""Ponte entre a tela do aplicativo e o núcleo de emissão.

A tela (HTML no celular) só conhece esta porta: manda o nome de uma operação e
os dados em JSON, recebe JSON. Nada de regra fiscal mora na tela.

    iniciar(pasta_de_dados)             uma vez, ao abrir o aplicativo
    chamar("emitir", '{"nota": {...}}')  -> '{"ok": true, "dado": {...}}'

Falha esperada volta como {"ok": false, "erro": "texto para o usuário"}.
"""
from __future__ import annotations

import base64
import copy
import dataclasses
import datetime as dt
import json
import os
import threading
import traceback
from decimal import Decimal

from . import atualizacao as canal, banco as B, certificado, consultas, dps, eventos, marca, presumido, real, reforma, remoto, sefin, simples, tabelas
from .documentos import (
    decimal_br,
    formata_cep,
    formata_documento,
    formata_moeda,
    formata_percentual,
    formata_telefone,
    limpa_documento,
    tipo_documento,
    valida_email,
)
from .emissao import Emissor, Resultado, dicas_para, sugestao_fiscal



def _numero(valor: Decimal | None) -> str:
    """Número para campo de digitação: duas casas e vírgula; vazio quando não há."""
    return "" if valor is None else f"{valor:.2f}".replace(".", ",")


class ErroDeUso(Exception):
    """Pedido que não pode ser atendido; o texto vai para a tela."""


# --- conversões ----------------------------------------------------------------

def _endereco(d: dict | None) -> dps.Endereco:
    d = d or {}
    return dps.Endereco(
        cep="".join(c for c in str(d.get("cep") or "") if c.isdigit()),
        logradouro=str(d.get("logradouro") or "").strip(),
        numero=str(d.get("numero") or "").strip(),
        complemento=str(d.get("complemento") or "").strip(),
        bairro=str(d.get("bairro") or "").strip(),
        municipio=str(d.get("municipio") or "").strip(),
    )


def _endereco_dict(e: dps.Endereco) -> dict:
    d = dataclasses.asdict(e)
    d["cep_formatado"] = formata_cep(e.cep) if e.cep else ""
    d["cidade"] = tabelas.nome_municipio(e.municipio)
    return d


def _tomador(d: dict | None) -> dps.Tomador:
    d = d or {}
    doc = str(d.get("documento") or "").strip()
    return dps.Tomador(
        documento=formata_documento(doc) if tipo_documento(doc) else doc,
        nome=" ".join(str(d.get("nome") or "").split()),
        email=str(d.get("email") or "").strip(),
        fone=str(d.get("fone") or "").strip(),
        endereco=_endereco(d.get("endereco")),
    )


def _tomador_dict(t: dps.Tomador, ident: int | None = None) -> dict:
    return {
        "id": ident,
        "documento": formata_documento(t.documento),
        "tipo": tipo_documento(t.documento),
        "nome": t.nome,
        "email": t.email,
        "fone": formata_telefone(t.fone) if t.fone else "",
        "endereco": _endereco_dict(t.endereco),
    }


def descricao_indop(codigo: str) -> str:
    """O indicador de operação em palavras do dia a dia."""
    info = tabelas.indops().get(codigo)
    if not info:
        return codigo
    onde = tabelas.sem_acento(info["incidencia"])
    if "estabelecimento do prestador" in onde:
        return "No meu endereço"
    if "local da presta" in onde:
        return "No cliente ou em outro local"
    if "imovel" in onde:
        return "Ligado a um imóvel"
    if "evento" in onde:
        return "Ligado a um evento"
    if "destinat" in onde:
        return "Entregue a outra pessoa"
    return "Serviço em geral"


def _dinheiro(valor) -> Decimal | None:
    v = decimal_br(valor) if not isinstance(valor, Decimal) else valor
    return v if v else None


class Ponte:
    def __init__(self, emissor: Emissor | None = None, demonstracao: bool = False, navegador: bool = False):
        self.emissor = emissor or Emissor(B.Banco())
        self.banco = self.emissor.banco
        # Demonstração (versão do navegador): o governo é simulado e a tela avisa em todo lugar.
        self.demonstracao = demonstracao
        # Versão do navegador com conta (iPhone, computador): não há certificado no aparelho;
        # a nota sai sempre pelo serviço de emissão (ver web/inicio_conta.py).
        self.navegador = navegador

    # --- estado geral ---------------------------------------------------------------
    def _certificado(self) -> dict:
        try:
            c = self.emissor.certificado()
        except certificado.CertificadoErro as e:
            return {"tem": False, "texto": str(e) if certificado.ha_guardado() else "Nenhum certificado cadastrado.", "situacao": "falta"}
        dias = c.dias_para_vencer()
        situacao = "vencido" if c.vencido() else ("vence" if dias <= 30 else "ok")
        texto = {
            "vencido": "Certificado vencido: é preciso renovar para emitir.",
            "vence": f"Vence em {dias} dias: providencie a renovação.",
            "ok": "",
        }[situacao]
        return {
            "tem": True, "situacao": situacao, "texto": texto, "titular": c.titular,
            "tipo": "e-CNPJ" if c.tipo == "PJ" else "e-CPF", "documento": formata_documento(c.documento),
            "valido_ate": c.valido_ate.strftime("%d/%m/%Y"), "dias": dias,
        }

    def estado(self) -> dict:
        em = self.banco.emitente()
        cert = self._certificado()
        ambiente = self.banco.ambiente()
        falta = []
        if em is None or not em.documento:
            falta.append("os dados da empresa")
        procuracao, vinculo = self.emissor.por_procuracao(), self.emissor.vinculo()
        if procuracao:
            if vinculo is None:
                falta.append("o vínculo para emitir sem certificado")
        elif not cert["tem"]:
            falta.append("o certificado digital")
        hoje = dt.date.today()
        rbt, folha = self.banco.ler("rbt12"), self.banco.ler("folha12")
        return {
            "versao": marca.VERSAO,
            "nome_programa": marca.NOME,
            "demonstracao": self.demonstracao,
            "navegador": self.navegador,
            "configurado": not falta,
            "falta": falta,
            "ambiente": ambiente,
            "teste": ambiente != sefin.PRODUCAO,
            "certificado": cert,
            "modo": "procuracao" if procuracao else "certificado",
            "servidor": self._servidor(),
            "vinculo": None if vinculo is None else {
                "procurador": vinculo.get("procurador") or {}, "cnpj": formata_documento(vinculo.get("cnpj") or ""), "servidor": vinculo["endereco"],
            },
            "empresa": None if em is None else {
                "documento": formata_documento(em.documento), "nome": em.nome, "regime": em.regime,
                "municipio": em.municipio, "cidade": tabelas.nome_municipio(em.municipio),
                "inscricao_municipal": em.inscricao_municipal, "fone": em.fone, "email": em.email, "serie": em.serie,
                "aliq_iss": _numero(em.aliq_iss), "aliq_pis": _numero(_padrao(em.regime).PIS if em.aliq_pis is None else em.aliq_pis),
                "aliq_cofins": _numero(_padrao(em.regime).COFINS if em.aliq_cofins is None else em.aliq_cofins),
            },
            "rbt12": "" if rbt is None else formata_moeda(Decimal(rbt)).replace("R$ ", ""),
            "folha12": "" if folha is None else formata_moeda(Decimal(folha)).replace("R$ ", ""),
            "numero_inicial": int(self.banco.ler(f"numero_inicial_{ambiente}", 1) or 1),
            "assinatura": self.emissor.perfil_assinatura(),
            "leiaute_r4": bool(self.banco.ler("leiaute_simples_r4", False)),
            "total_mes": formata_moeda(self.banco.total_do_mes(ambiente, hoje.year, hoje.month)),
            "total_ano": formata_moeda(self.banco.total_do_ano(ambiente, hoje.year)),
            "hoje": hoje.isoformat(),
            "fim_pis_cofins": reforma.FIM_PIS_COFINS.isoformat(),
            "motivos_cancelamento": [{"codigo": k, "nome": v} for k, v in eventos.MOTIVOS_CANCELAMENTO.items()],
        }

    # --- empresa e certificado --------------------------------------------------------
    def salvar_empresa(self, dados: dict, confirmar_producao: bool = False) -> dict:
        em = self.banco.emitente() or dps.Emitente()
        em.documento = formata_documento(str(dados.get("documento") or "").strip())
        em.nome = " ".join(str(dados.get("nome") or "").split())
        em.regime = str(dados.get("regime") or dps.MEI)
        em.municipio = str(dados.get("municipio") or "")
        em.inscricao_municipal = str(dados.get("inscricao_municipal") or "").strip()
        em.fone = str(dados.get("fone") or "").strip()
        em.email = str(dados.get("email") or "").strip()
        em.serie = str(dados.get("serie") or "1").strip() or "1"
        falhas = []
        if tipo_documento(em.documento) != "CNPJ":
            falhas.append("Informe um CNPJ válido.")
        if not em.nome:
            falhas.append("Informe o nome da empresa.")
        if em.regime not in dps.REGIMES:
            falhas.append("Escolha o regime: MEI, Simples Nacional, Lucro Presumido ou Lucro Real.")
        if em.regime in dps.FORA_DO_SIMPLES:
            em.aliq_iss = decimal_br(dados.get("aliq_iss"))
            pis, cofins = decimal_br(dados.get("aliq_pis")), decimal_br(dados.get("aliq_cofins"))
            em.aliq_pis = _padrao(em.regime).PIS if pis is None else pis
            em.aliq_cofins = _padrao(em.regime).COFINS if cofins is None else cofins
            if em.aliq_iss is None or not (Decimal("0") < em.aliq_iss <= Decimal("5")):
                falhas.append("Informe a alíquota do ISS da sua cidade para o seu serviço (de 2% a 5%).")
            if not (Decimal("0") <= em.aliq_pis < Decimal("100")) or not (Decimal("0") <= em.aliq_cofins < Decimal("100")):
                falhas.append("As alíquotas de PIS e COFINS devem ficar entre 0 e 99,99.")
        if not tabelas.municipio(em.municipio):
            falhas.append("Escolha a cidade na lista.")
        if not (em.serie.isdigit() and 1 <= int(em.serie) <= 49999):
            falhas.append("A série deve ficar entre 1 e 49999.")
        if em.email and not valida_email(em.email):
            falhas.append("O e-mail não parece válido.")
        inicial = str(dados.get("numero_inicial") or "1").strip()
        if not (inicial.isdigit() and int(inicial) >= 1):
            falhas.append("O número inicial deve ser 1 ou maior.")
        ambiente = str(dados.get("ambiente") or self.banco.ambiente())
        if ambiente not in (sefin.PRODUCAO, sefin.HOMOLOGACAO):
            falhas.append("Ambiente inválido.")
        if falhas:
            raise ErroDeUso(" ".join(falhas))
        if ambiente == sefin.PRODUCAO and self.banco.ambiente() != sefin.PRODUCAO and not confirmar_producao:
            return {"confirmar_producao": True}
        self.banco.gravar_emitente(em)
        self.banco.gravar("ambiente", ambiente)
        self.banco.gravar(f"numero_inicial_{ambiente}", int(inicial))
        if em.regime == dps.SIMPLES:
            self.banco.gravar("rbt12", decimal_br(dados.get("rbt12")))
            self.banco.gravar("folha12", decimal_br(dados.get("folha12")))
        if dados.get("assinatura") in ("sha256", "sha1"):
            self.banco.gravar("assinatura", dados["assinatura"])
        if "leiaute_r4" in dados:
            self.banco.gravar("leiaute_simples_r4", bool(dados["leiaute_r4"]))
        self.emissor._cliente = None
        return self.estado()

    def simular_simples(self, rbt12, folha12=None) -> dict:
        """Alíquotas dos três anexos para o faturamento informado (mostradas na configuração)."""
        rbt = decimal_br(rbt12)
        if rbt is None:
            return {"linhas": []}
        linhas = []
        try:
            for anexo in ("III", "IV", "V"):
                c = simples.calcular(anexo, rbt)
                iss = f", ISS de {formata_percentual(c.iss_efetivo)}" if c.iss_efetivo is not None else ""
                linhas.append(f"Anexo {anexo}: {c.faixa}ª faixa, alíquota efetiva de {formata_percentual(c.efetiva)}{iss}")
            folha = decimal_br(folha12)
            r = simples.fator_r(folha, rbt) if folha is not None else None
            if r is not None:
                destino = "Anexo III" if r >= simples.FATOR_R_MINIMO else "Anexo V"
                linhas.append(f"Fator R: {formata_percentual(r * 100)} (atividades sujeitas ao fator R vão para o {destino})")
            if rbt > simples.SUBLIMITE:
                linhas.append("Acima de R$ 3.600.000,00 o ISS é recolhido fora do Simples: esta versão ainda não emite nesse caso.")
        except simples.SimplesErro as e:
            linhas = [str(e)]
        return {"linhas": linhas}

    def guardar_certificado(self, arquivo_b64: str, senha: str) -> dict:
        if self.navegador:
            raise ErroDeUso("No navegador a nota sai pelo serviço de emissão, sem certificado no aparelho. Para emitir com o seu certificado, use o aplicativo Android.")
        try:
            dados = base64.b64decode(arquivo_b64 or "", validate=False)
        except ValueError as e:
            raise ErroDeUso("O arquivo do certificado não pôde ser lido.") from e
        if not dados:
            raise ErroDeUso("Escolha o arquivo do certificado.")
        cert = certificado.guardar(dados, senha or "")
        self.emissor.trocar_certificado(cert)
        saida = self.estado()
        saida["sugestao_cnpj"] = formata_documento(cert.documento) if cert.tipo == "PJ" else ""
        saida["sugestao_nome"] = cert.titular
        return saida

    def remover_certificado(self) -> dict:
        certificado.remover_guardado()
        self.emissor.trocar_certificado(None)
        return self.estado()

    def testar_conexao(self) -> dict:
        em = self.banco.emitente()
        if em is None or not em.municipio:
            raise ErroDeUso("Salve os dados da empresa antes de testar.")
        texto = self.emissor.cliente(self.banco.ambiente()).testar(em.municipio)
        return {"texto": ("Demonstração: governo simulado. " if self.demonstracao else "") + texto}

    # --- emissão por procuração (sem certificado próprio) ---------------------------------
    def _servidor(self) -> str:
        return str(self.banco.ler("servidor_procuracao") or marca.SERVIDOR_PROCURACAO or "")

    def definir_modo(self, modo: str, servidor: str | None = None) -> dict:
        """Escolhe entre emitir com o certificado do aparelho ou por procuração."""
        if modo not in ("certificado", "procuracao"):
            raise ErroDeUso("Modo de emissão inválido.")
        if self.navegador and modo == "certificado":
            raise ErroDeUso("No navegador a nota sai pelo serviço de emissão, sem certificado no aparelho. Para emitir com o seu certificado, use o aplicativo Android.")
        if servidor is not None:
            servidor = servidor.strip()
            if servidor:
                servidor = remoto.confere_endereco(servidor)
            self.banco.gravar("servidor_procuracao", servidor)
        if modo == "procuracao" and not self._servidor():
            raise ErroDeUso("O serviço de emissão por procuração ainda não está disponível nesta versão.")
        self.banco.gravar("modo_emissao", modo)
        self.emissor._cliente = None
        return self.estado()

    def procuradora(self) -> dict:
        """Nome e CNPJ da empresa que o cliente autoriza no Portal de Serviços da Receita."""
        if not self._servidor():
            raise ErroDeUso("O serviço de emissão por procuração ainda não está disponível nesta versão.")
        return remoto.sobre(self._servidor(), self.emissor._transporte_remoto)["procurador"]

    def vincular(self, codigo: str) -> dict:
        em = self.banco.emitente()
        if em is None or tipo_documento(em.documento) != "CNPJ":
            raise ErroDeUso("Salve os dados da empresa antes de vincular.")
        if not self._servidor():
            raise ErroDeUso("O serviço de emissão por procuração ainda não está disponível nesta versão.")
        if not str(codigo or "").strip():
            raise ErroDeUso("Digite o código de ativação.")
        cnpj = limpa_documento(em.documento)
        r = remoto.ativar(self._servidor(), cnpj, codigo, f"{marca.NOME} {marca.VERSAO}", self.emissor._transporte_remoto)
        self.emissor.vincular(self._servidor(), r["chave"], cnpj, r.get("procurador") or {})
        self.banco.gravar("modo_emissao", "procuracao")
        return self.estado()

    def desvincular(self) -> dict:
        try:
            cliente = self.emissor.cliente()
            if isinstance(cliente, remoto.ClienteRemoto):
                cliente.desvincular()
        except (sefin.SefinErro, certificado.CertificadoErro):
            pass  # sem rede o aparelho esquece a chave do mesmo jeito; ela não serve a mais ninguém
        self.emissor.desvincular()
        return self.estado()

    def atualizacao(self) -> dict:
        """Há versão mais nova do aplicativo publicada? Na demonstração do navegador não se aplica."""
        return dict(canal.SEM_NOVIDADE) if (self.demonstracao or self.navegador) else canal.consultar()

    def certificado_demonstracao(self) -> dict:
        """Só na demonstração: cria um certificado de mentira para experimentar o programa."""
        if not self.demonstracao:
            raise ErroDeUso("Disponível só na demonstração.")
        em = self.banco.emitente()
        cnpj = limpa_documento(em.documento) if em and tipo_documento(em.documento) == "CNPJ" else "11222333000181"
        return self.guardar_certificado(base64.b64encode(pfx_de_demonstracao(cnpj)).decode("ascii"), "demonstracao")

    # --- buscas -----------------------------------------------------------------------
    def buscar_municipios(self, texto: str) -> list:
        return [{"codigo": m[0], "nome": f"{m[1]} - {m[2]}"} for m in tabelas.buscar_municipios(texto or "", 12)]

    def buscar_servicos(self, texto: str) -> list:
        achados = tabelas.buscar_servicos(texto, 60) if (texto or "").strip() else tabelas.servicos()[:60]
        return [{"codigo": c, "formatado": tabelas.formata_servico(c), "descricao": d} for c, d in achados]

    def detalhes_servico(self, codigo: str) -> dict:
        s = tabelas.servico(codigo)
        if not s:
            raise ErroDeUso("Serviço não encontrado na lista nacional.")
        sug = sugestao_fiscal(codigo)
        return {
            "codigo": codigo, "formatado": tabelas.formata_servico(codigo), "descricao": s[1],
            "nbs": [{"codigo": c, "nome": f"{tabelas.formata_nbs(c)}  {d}"} for c, d in tabelas.nbs_do_servico(codigo)],
            "onde": [
                {"codigo": c, "nome": descricao_indop(c)}
                for c in tabelas.indops_do_servico(codigo) if tabelas.indops().get(c, {}).get("nfse")
            ],
            "sugestao": sug,
            "exige": tabelas.grupo_exigido(codigo),
        }

    def buscar_cep(self, cep: str) -> dict | None:
        e = consultas.endereco_do_cep(cep)
        return _endereco_dict(e) if e else None

    def buscar_cnpj(self, cnpj: str) -> dict | None:
        e = consultas.empresa_do_cnpj(cnpj)
        if e is None:
            return None
        regime, motivo = consultas.regime_sugerido(e)
        return {
            "nome": e.nome, "email": e.email, "fone": e.fone, "situacao": e.situacao, "mei": e.mei, "simples": e.simples,
            "endereco": _endereco_dict(e.endereco) if e.endereco else None,
            "regime": regime, "regime_motivo": motivo,   # regime descoberto sozinho, para a pessoa só conferir
        }

    # --- clientes e serviços ----------------------------------------------------------------
    def clientes(self, busca: str = "") -> list:
        return [_tomador_dict(t, ident) for ident, t in self.banco.clientes(busca or "")]

    def salvar_cliente(self, cliente: dict, id: int | None = None) -> dict:
        t = _tomador(cliente)
        if t.documento and not tipo_documento(t.documento):
            raise ErroDeUso("O CPF ou CNPJ é inválido.")
        if not t.nome:
            raise ErroDeUso("Informe o nome do cliente.")
        if t.email and not valida_email(t.email):
            raise ErroDeUso("O e-mail não parece válido.")
        return {"id": self.banco.salvar_cliente(t, id)}

    def apagar_cliente(self, id: int) -> dict:
        self.banco.apagar_cliente(int(id))
        return {}

    def _servico_dict(self, s: dict) -> dict:
        valor = decimal_br(s.get("valor") or "")
        oficial = tabelas.servico(s["codigo"])
        return {
            **{k: s.get(k, "") for k in ("id", "apelido", "codigo", "descricao", "nbs", "ind_op", "cclass", "ativ_sn")},
            "formatado": tabelas.formata_servico(s["codigo"]),
            "oficial": oficial[1] if oficial else "",
            "valor": "" if not valor else formata_moeda(valor).replace("R$ ", ""),
            "valor_formatado": formata_moeda(valor) if valor else "",
        }

    def servicos(self) -> list:
        return [self._servico_dict(s) for s in self.banco.servicos()]

    def salvar_servico(self, servico: dict, id: int | None = None) -> dict:
        codigo = str(servico.get("codigo") or "")
        if not str(servico.get("apelido") or "").strip():
            raise ErroDeUso("Dê um nome ao serviço.")
        if not tabelas.servico(codigo):
            raise ErroDeUso("Escolha o serviço na lista nacional.")
        sug = sugestao_fiscal(codigo)
        cclass = str(servico.get("cclass") or sug["cclass"])
        valor = decimal_br(servico.get("valor") or "")
        dados = {
            "apelido": str(servico["apelido"]).strip(), "codigo": codigo,
            "descricao": str(servico.get("descricao") or "").strip(),
            "valor": f"{valor:.2f}" if valor else "",
            "nbs": str(servico.get("nbs") or sug["nbs"]), "ind_op": str(servico.get("ind_op") or sug["ind_op"]),
            "cclass": cclass, "cst": cclass[:3], "ativ_sn": sug["ativ_sn"],
        }
        return {"id": self.banco.salvar_servico(dados, id)}

    def apagar_servico(self, id: int) -> dict:
        self.banco.apagar_servico(int(id))
        return {}

    # --- a nota ------------------------------------------------------------------------------
    def _nota(self, f: dict) -> dps.Nota:
        """Monta a nota a partir do formulário da tela."""
        nota = self.emissor.nova_nota()
        em = nota.emitente
        if not f.get("sem_cliente"):
            nota.tomador = _tomador(f.get("cliente"))
        s = f.get("servico") or {}
        codigo = str(s.get("codigo") or "")
        nota.servico = dps.Servico(
            codigo=codigo,
            descricao=str(s.get("descricao") or "").strip(),
            nbs=str(s.get("nbs") or ""),
            municipio_prestacao=str(s.get("municipio_prestacao") or "") or em.municipio,
            ativ_sn=str(s.get("ativ_sn") or ""),
            informacoes=str(s.get("informacoes") or "").strip(),
        )
        t = nota.trib
        t.ind_op = str(s.get("ind_op") or "")
        t.cclass = str(s.get("cclass") or "") or "000001"
        t.cst = t.cclass[:3]
        t.desconto_incondicionado = _dinheiro(f.get("desconto"))
        if em.regime == dps.SIMPLES:
            retido = bool(f.get("iss_retido"))
            t.retencao_iss = "2" if retido else "1"
            t.aliquota_iss = decimal_br(f.get("aliquota_iss")) if retido else None
            t.ret_irrf = _dinheiro(f.get("ret_irrf"))
            t.ret_csll = _dinheiro(f.get("ret_csll"))
            t.ret_cp = _dinheiro(f.get("ret_cp"))
            t.perc_tributos_sn = decimal_br(f.get("perc_sn"))
        elif em.regime in dps.FORA_DO_SIMPLES:
            t.retencao_iss = "2" if f.get("iss_retido") else "1"
            # Só vai na nota quando a cidade não está ativa no sistema nacional (E0617, E0619).
            t.aliquota_iss = em.aliq_iss if f.get("informar_aliquota") else None
            t.ret_irrf = _dinheiro(f.get("ret_irrf"))
            t.ret_csll = _dinheiro(f.get("ret_csll"))
            t.ret_cp = _dinheiro(f.get("ret_cp"))
            t.pis_cofins_retidos = bool(f.get("pis_cofins_retidos"))
        nota.valor = decimal_br(f.get("valor")) or Decimal("0")
        try:
            nota.competencia = dt.date.fromisoformat(str(f.get("data") or ""))
        except ValueError:
            nota.competencia = dt.date.today()
        if not reforma.tem_pis_cofins(nota.competencia):
            t.pis_cofins_retidos = False   # a tela esconde a opção; marca antiga do formulário não vale
        return nota

    def _formulario(self, nota: dps.Nota) -> dict:
        """O inverso de _nota: preenche a tela com uma nota guardada."""
        em = self.banco.emitente()
        t = nota.trib
        num = lambda v: "" if not v else formata_moeda(v).replace("R$ ", "")  # noqa: E731
        return {
            "sem_cliente": False,
            "cliente": _tomador_dict(nota.tomador),
            "servico": {
                "codigo": nota.servico.codigo, "descricao": nota.servico.descricao, "nbs": nota.servico.nbs,
                "ind_op": t.ind_op, "cclass": t.cclass, "ativ_sn": nota.servico.ativ_sn,
                "informacoes": nota.servico.informacoes,
                "municipio_prestacao": "" if em and nota.servico.municipio_prestacao == em.municipio else nota.servico.municipio_prestacao,
                "cidade_prestacao": tabelas.nome_municipio(nota.servico.municipio_prestacao),
            },
            "valor": num(nota.valor),
            "data": (nota.competencia or dt.date.today()).isoformat(),
            "desconto": num(t.desconto_incondicionado),
            "iss_retido": t.retencao_iss == "2",
            "aliquota_iss": "" if t.aliquota_iss is None else f"{t.aliquota_iss:.2f}".replace(".", ","),
            "ret_irrf": num(t.ret_irrf), "ret_csll": num(t.ret_csll), "ret_cp": num(t.ret_cp), "perc_sn": "",
        }

    def conferir(self, nota: dict) -> dict:
        """Confere o formulário e calcula o resumo mostrado antes de emitir."""
        n = self._nota(nota)
        em = n.emitente
        pronta = copy.deepcopy(n)
        pronta.emissao = dps.agora_para_emissao()
        pronta.numero = max(1, pronta.numero)
        self.emissor.completar(pronta)
        problemas = dps.validar(pronta, self.emissor.leiaute())
        impeditivos = dps.impeditivos(problemas)
        valor = n.valor
        desconto = n.trib.desconto_incondicionado or Decimal("0")
        retido = sum((v or Decimal("0")) for v in (n.trib.ret_irrf, n.trib.ret_csll, n.trib.ret_cp))
        iss_retido = Decimal("0")
        pc_retido = Decimal("0")
        detalhe = []
        linhas = []
        alerta = ""
        por_fora = None   # CBS e IBS estimados, somados ao preço (de 2027 em diante)
        competencia = n.competencia or dt.date.today()
        if em.regime == dps.MEI:
            ano = (n.competencia or dt.date.today()).year
            feito = self.banco.total_do_ano(n.ambiente, ano)
            limite = Decimal(str(self.banco.ler("limite_mei", reforma.limite_mei(ano))))
            linhas.append("MEI não destaca imposto na nota: o que você paga é o DAS mensal, de valor fixo.")
            linhas.append(f"Emitido por aqui em {ano}: {formata_moeda(feito)} de {formata_moeda(limite)} do limite anual do MEI.")
            if feito + valor > limite:
                alerta = "Com esta nota o total do ano passa do limite do MEI. Fale com seu contador antes de emitir."
        elif em.regime == dps.SIMPLES:
            calc = None
            try:
                calc = self.emissor.calculo_simples(n.servico.codigo, pronta.servico.ativ_sn) if n.servico.codigo else None
            except simples.SimplesErro as e:
                alerta = str(e)
            informado = n.trib.perc_tributos_sn
            perc = informado if informado is not None else (calc.efetiva if calc else None)
            if perc is not None:
                base = max(valor - desconto, Decimal("0"))
                anexo = f"Anexo {calc.anexo}, " if calc and informado is None else ""
                linhas.append(
                    f"Simples Nacional ({anexo}alíquota efetiva de {formata_percentual(perc)}): cerca de "
                    f"{formata_moeda(base * perc / 100)} de tributos, pagos no DAS do mês."
                )
            elif self.banco.ler("rbt12") is None:
                linhas.append("Para calcular os tributos, informe o faturamento dos últimos 12 meses em Minha empresa.")
            if n.trib.retencao_iss == "2" and pronta.trib.aliquota_iss is not None:
                iss_retido = ((valor - desconto) * pronta.trib.aliquota_iss / 100).quantize(Decimal("0.01"))
                linhas.append(f"ISS retido pelo cliente ({formata_percentual(pronta.trib.aliquota_iss)}): {formata_moeda(iss_retido)}.")
            if reforma.cobrado_por_fora(competencia):
                linhas.append(
                    "No Simples, a CBS e o IBS vão dentro do DAS. Quem optou por pagá-los fora do DAS "
                    "(modelo híbrido) ainda não é atendido por esta versão."
                )
        elif em.regime in dps.FORA_DO_SIMPLES:
            tr = pronta.trib
            base = max(valor - desconto, Decimal("0"))
            iss = (em.aliq_iss or Decimal("0")) if tr.trib_issqn == "1" else Decimal("0")
            antigos = reforma.tem_pis_cofins(competencia)   # PIS e COFINS: só até dezembro de 2026
            pis, cofins = (tr.aliq_pis or Decimal("0"), tr.aliq_cofins or Decimal("0")) if antigos else (Decimal("0"), Decimal("0"))
            partes = (("ISS", iss),) + ((("PIS", pis), ("COFINS", cofins)) if antigos else ())
            if em.regime != dps.REAL:   # no lucro real, IRPJ e CSLL incidem sobre o lucro do período, não sobre a nota
                partes += (("IRPJ", presumido.IRPJ), ("CSLL", presumido.CSLL))
            total = sum((a for _, a in partes), Decimal("0"))
            detalhe = [{"nome": nome, "perc": formata_percentual(a), "valor": formata_moeda(base * a / 100)} for nome, a in partes]
            fora = reforma.cobrado_por_fora(competencia)
            governo = "" if fora else " O IBS e a CBS são calculados pelo governo."
            dentro = " dentro do preço" if fora else ""
            if em.regime == dps.REAL:
                linhas.append(f"Lucro real: cerca de {formata_moeda(base * total / 100)} de tributos{dentro or ' sobre esta nota'} ({formata_percentual(total)} do valor).")
                linhas.append("O IRPJ e a CSLL não entram aqui: no lucro real incidem sobre o lucro do período." + governo)
            else:
                linhas.append(f"Lucro presumido: cerca de {formata_moeda(base * total / 100)} de tributos{dentro} ({formata_percentual(total)} do valor).")
                linhas.append("Estimativa básica, sem o adicional de 10% do IRPJ." + governo)
            if fora:
                linhas.append("O PIS e a COFINS deixaram de existir em 01/01/2027 e não entram mais na nota.")
                por_fora = reforma.estimativa(competencia, valor, desconto, (base * iss / 100).quantize(Decimal("0.01")), tr.cclass)
                if por_fora is not None:
                    a = por_fora.aliquotas
                    detalhe += [
                        {"nome": "CBS", "perc": formata_percentual(a.cbs), "valor": formata_moeda(por_fora.cbs)},
                        {"nome": "IBS", "perc": formata_percentual(a.ibs), "valor": formata_moeda(por_fora.ibs)},
                    ]
                    linhas.append(
                        f"A CBS e o IBS são cobrados por fora: cerca de {formata_moeda(por_fora.total)} somados ao preço "
                        f"({formata_percentual(a.cbs + a.ibs)} sobre o valor do serviço menos o ISS). O valor exato é calculado pelo governo na emissão."
                    )
                elif reforma.aliquotas(competencia) is None:
                    linhas.append(
                        f"A CBS e o IBS são cobrados por fora do preço, mas as alíquotas de {competencia.year} ainda não estão neste programa: "
                        "o valor é calculado pelo governo na emissão."
                    )
                else:
                    linhas.append(
                        f"Este serviço tem regra própria de CBS e IBS (classificação {tr.cclass}): "
                        "o valor é calculado pelo governo na emissão e somado ao preço."
                    )
            if tr.retencao_iss == "2":
                iss_retido = (base * iss / 100).quantize(Decimal("0.01"))
                linhas.append(f"ISS retido pelo cliente ({formata_percentual(iss)}): {formata_moeda(iss_retido)}.")
            if tr.pis_cofins_retidos:
                pc_retido = (base * (pis + cofins) / 100).quantize(Decimal("0.01"))
                linhas.append(f"PIS e COFINS retidos pelo cliente ({formata_percentual(pis + cofins)}): {formata_moeda(pc_retido)}.")
        mostra_liquido = bool(desconto or retido or iss_retido or pc_retido)
        liquido = valor - desconto - retido - iss_retido - pc_retido
        estado = self.estado()
        comecou = bool(n.servico.codigo or valor or n.servico.descricao or n.tomador.documento)
        return {
            "valor": formata_moeda(valor),
            "tributos": linhas,
            "alerta": alerta,
            "detalhe": detalhe,
            "liquido": formata_moeda(liquido) if mostra_liquido else "",
            # Total da nota com os tributos por fora: vTotNF = vLiq + vCBS + vIBSTot (Anexo I, de 2027 em diante).
            "total_cliente": formata_moeda(liquido + por_fora.total) if por_fora is not None else "",
            "problemas": [{"campo": p.campo, "texto": p.texto} for p in impeditivos] if comecou else [],
            "avisos": [p.texto for p in problemas if p.aviso],
            "motivo_endereco": dps.exige_tomador_com_endereco(pronta),
            "pode_emitir": estado["configurado"] and not impeditivos,
            "regime": em.regime,
            "classificacao": {"nbs": pronta.servico.nbs, "ind_op": pronta.trib.ind_op, "cclass": pronta.trib.cclass},
        }

    def _resultado(self, r: Resultado) -> dict:
        reg = self.banco.nota(r.nota_id) if r.nota_id is not None else None
        return {
            "ok": r.ok, "situacao": r.situacao, "id": r.nota_id, "chave": r.chave, "numero": r.numero_nfse,
            "texto": r.texto, "mensagens": r.mensagens, "dicas": self._dicas(r.mensagens),
            "problemas": [{"campo": p.campo, "texto": p.texto} for p in dps.impeditivos(r.problemas)],
            "teste": bool(reg) and reg["ambiente"] != sefin.PRODUCAO,
            "demonstracao": self.demonstracao,
            "cliente": (reg["cliente_nome"] or "Consumidor não identificado") if reg else "",
            "valor": formata_moeda(Decimal(reg["valor"])) if reg else "",
        }

    def _dicas(self, mensagens: list[str]) -> list[str]:
        """Por procuração, a recusa E0718 quer dizer que a procuração não existe ou venceu."""
        v = self.emissor.vinculo() if self.emissor.por_procuracao() else None
        if v and any("E0718" in m for m in mensagens):
            quem = v.get("procurador") or {}
            return [
                f"O governo não achou a procuração. No Portal de Serviços da Receita (servicos.receitafederal.gov.br), em Nova Autorização, "
                f"autorize {quem.get('nome') or 'a procuradora'} ({quem.get('documento') or 'CNPJ indicado em Minha empresa'}) para o serviço da NFS-e e emita de novo.",
                "Confira também se a procuração está dentro da validade e se foi feita pelo CNPJ desta empresa.",
            ]
        return dicas_para(mensagens)

    def emitir(self, nota: dict, id: int | None = None) -> dict:
        return self._resultado(self.emissor.emitir(self._nota(nota), id))

    def salvar_rascunho(self, nota: dict, id: int | None = None) -> dict:
        n = self._nota(nota)
        if id is not None:
            reg = self.banco.nota(int(id))
            if reg:
                n.numero = reg["numero"]
        return {"id": self.emissor.salvar_rascunho(n, id)}

    def resolver(self, id: int) -> dict:
        return self._resultado(self.emissor.resolver(int(id)))

    def cancelar(self, id: int, motivo: str, texto: str) -> dict:
        return self._resultado(self.emissor.cancelar(int(id), str(motivo), str(texto)))

    def notas(self, busca: str = "") -> list:
        saida = []
        for n in self.banco.notas(self.banco.ambiente(), busca or ""):
            data = n["competencia"] or n["criada_em"]
            saida.append({
                "id": n["id"], "situacao": n["situacao"], "nome_situacao": B.NOME_SITUACAO.get(n["situacao"], n["situacao"]),
                "numero": n["numero_nfse"], "data": f"{data[8:10]}/{data[5:7]}/{data[:4]}" if len(data) >= 10 else "",
                "cliente": n["cliente_nome"] or "Consumidor não identificado",
                "descricao": " ".join(n["descricao"].split())[:120],
                "valor": formata_moeda(Decimal(n["valor"] or "0")),
            })
        return saida

    def nota(self, id: int) -> dict:
        reg = self.banco.nota(int(id))
        if not reg:
            raise ErroDeUso("Nota não encontrada.")
        mensagens = [m for m in (reg["mensagens"] or "").split("\n") if m]
        data = reg["competencia"] or reg["criada_em"]
        return {
            "id": reg["id"], "situacao": reg["situacao"], "nome_situacao": B.NOME_SITUACAO.get(reg["situacao"], reg["situacao"]),
            "numero": reg["numero_nfse"], "chave": reg["chave"],
            "data": f"{data[8:10]}/{data[5:7]}/{data[:4]}" if len(data) >= 10 else "",
            "cliente": reg["cliente_nome"] or "Consumidor não identificado",
            "documento": formata_documento(reg["cliente_documento"]),
            "descricao": reg["descricao"], "valor": formata_moeda(Decimal(reg["valor"] or "0")),
            "mensagens": mensagens, "dicas": dicas_para(mensagens) if reg["situacao"] == B.REJEITADA else [],
            "teste": reg["ambiente"] != sefin.PRODUCAO,
            "formulario": self._formulario(B.nota_de_texto(reg["dados"])),
        }

    def apagar_nota(self, id: int) -> dict:
        if not self.banco.apagar_nota(int(id)):
            raise ErroDeUso("Só é possível apagar rascunho ou nota recusada.")
        return {}

    def arquivo_pdf(self, id: int) -> dict:
        """Gera o PDF da nota e devolve o caminho, para abrir ou compartilhar."""
        caminho = self.emissor.exportar_pdf(int(id))
        return {"caminho": str(caminho), "nome": caminho.name}

    def arquivo_xml(self, id: int) -> dict:
        caminho = self.emissor.exportar_xml(int(id))
        return {"caminho": str(caminho), "nome": caminho.name}


    # --- verificação do próprio aplicativo ----------------------------------------------------
    def autoteste(self) -> dict:
        """Confere, no aparelho, as peças de que a emissão depende. Não envia nada ao governo."""
        from . import assinatura, xmlu

        itens = []

        def passo(nome, funcao):
            try:
                itens.append({"item": nome, "ok": True, "detalhe": funcao() or ""})
            except Exception as e:  # cada passo relata a própria falha
                itens.append({"item": nome, "ok": False, "detalhe": f"{type(e).__name__}: {e}"})

        def nota_modelo():
            n = dps.Nota()
            n.emitente = dps.Emitente(documento="11222333000181", regime=dps.MEI, municipio="4314902")
            n.servico = dps.Servico(codigo="060101", descricao="Serviço de verificação", nbs="126021000")
            n.trib.ind_op = "030101"
            n.valor = Decimal("10.00")
            n.numero = 1
            n.emissao = dps.agora_para_emissao()
            n.competencia = n.emissao.date()
            return n

        def banco():
            self.banco.gravar("autoteste", dt.datetime.now().isoformat())
            return "leitura e gravação" if self.banco.ler("autoteste") else None

        def tabelas_oficiais():
            return f"{len(tabelas.municipios())} municípios, {len(tabelas.servicos())} serviços"

        def esquema():
            if dps._esquema(str(dps.XSD_DPS)) is None:
                raise RuntimeError("validador do esquema oficial indisponível")
            raiz = dps.montar(nota_modelo())
            falhas = dps.conferir_esquema(raiz)
            if falhas:
                raise RuntimeError(falhas[0])
            ruim = dps.montar(nota_modelo())
            ruim[0].remove(ruim[0].find(f"{{{dps.NS}}}finNFSe"))
            if not dps.conferir_esquema(ruim):
                raise RuntimeError("o validador aceitou um documento errado")
            return "aceita documento certo e recusa documento errado"

        def cofre():
            segredo = os.urandom(64)
            if certificado.desproteger(certificado.proteger(segredo)) != segredo:
                raise RuntimeError("o dado protegido voltou diferente")
            return "guarda e recupera"

        def assinar():
            cert = self.emissor.certificado()
            raiz = dps.montar(nota_modelo())
            assinatura.assinar(raiz, raiz[0].get("Id"), cert, self.emissor.perfil_assinatura())
            assinatura.verificar(xmlu.analisa(dps.xml_bytes(raiz)))
            return "assina e confere com o certificado cadastrado"

        def pdf():
            from . import danfse

            raiz = dps.montar(nota_modelo())
            nota = xmlu.E(dps.NS, "NFSe", versao="1.02")
            inf = xmlu.sub(nota, dps.NS, "infNFSe", Id="NFS" + "4314902" + "2" + "2" + "11222333000181" + "0" * 12 + "1" + "2612" + "00001" + "TEST" + "1")
            for nome, valor in (("xLocEmi", "Porto Alegre"), ("xLocPrestacao", "Porto Alegre"), ("nNFSe", "1"), ("xTribNac", "Verificação"),
                                ("ambGer", "2"), ("cStat", "100"), ("dhProc", "2026-01-01T00:00:00-03:00")):
                xmlu.sub(inf, dps.NS, nome, valor)
            xmlu.sub(xmlu.sub(inf, dps.NS, "valores"), dps.NS, "vLiq", "10.00")
            inf.append(raiz)
            dado = danfse.gerar(xmlu.documento(nota))
            if not dado.startswith(b"%PDF"):
                raise RuntimeError("o arquivo gerado não é PDF")
            return f"documento de {len(dado) // 1024} KB"

        passo("Banco de dados", banco)
        passo("Tabelas oficiais", tabelas_oficiais)
        passo("Conferência do formato da nota", esquema)
        passo("Proteção do certificado", cofre)
        if certificado.ha_guardado() or self.emissor._cert is not None:
            passo("Assinatura digital", assinar)
        else:
            itens.append({"item": "Assinatura digital", "ok": None, "detalhe": "cadastre o certificado para verificar"})
        passo("Geração do PDF", pdf)
        return {"itens": itens, "tudo_certo": all(i["ok"] is not False for i in itens)}

# --- porta única ----------------------------------------------------------------------

def _padrao(regime: str):
    """De onde vêm as alíquotas padrão de PIS e COFINS de quem está fora do Simples."""
    return real if regime == dps.REAL else presumido


_ponte: Ponte | None = None
_trava = threading.Lock()
_PUBLICOS = {
    "estado", "salvar_empresa", "simular_simples", "guardar_certificado", "remover_certificado", "testar_conexao",
    "buscar_municipios", "buscar_servicos", "detalhes_servico", "buscar_cep", "buscar_cnpj",
    "clientes", "salvar_cliente", "apagar_cliente", "servicos", "salvar_servico", "apagar_servico",
    "conferir", "emitir", "salvar_rascunho", "resolver", "cancelar", "notas", "nota", "apagar_nota",
    "arquivo_pdf", "arquivo_xml", "autoteste", "certificado_demonstracao", "atualizacao",
    "definir_modo", "procuradora", "vincular", "desvincular",
}


def iniciar(pasta_dados: str | None = None, emissor: Emissor | None = None, demonstracao: bool = False, navegador: bool = False) -> None:
    """Prepara a ponte. No Android, liga a proteção do certificado ao cofre do aparelho."""
    global _ponte
    with _trava:
        if pasta_dados:
            os.environ["NOTADIRETA_DADOS"] = pasta_dados
        if emissor is None:
            _ligar_cofre_android()
        _ponte = Ponte(emissor, demonstracao, navegador)


def _ligar_cofre_android() -> None:
    try:
        from java import jclass  # só existe dentro do aplicativo Android (Chaquopy)
    except ImportError:
        return
    cofre = jclass("com.notadireta.app.Cofre")
    certificado.usar_cofre(
        lambda dados: base64.b64decode(str(cofre.proteger(base64.b64encode(dados).decode("ascii")))),
        lambda dados: base64.b64decode(str(cofre.desproteger(base64.b64encode(dados).decode("ascii")))),
    )


def chamar(metodo: str, argumentos_json: str = "{}") -> str:
    """Executa uma operação e devolve JSON: {"ok": true, "dado": ...} ou {"ok": false, "erro": "..."}."""
    try:
        if _ponte is None:
            iniciar()
        if metodo not in _PUBLICOS:
            raise ErroDeUso(f"Operação desconhecida: {metodo}")
        argumentos = json.loads(argumentos_json or "{}")
        if not isinstance(argumentos, dict):
            raise ErroDeUso("Argumentos inválidos.")
        return json.dumps({"ok": True, "dado": getattr(_ponte, metodo)(**argumentos)}, ensure_ascii=False)
    except (ErroDeUso, certificado.CertificadoErro, sefin.SefinErro) as e:
        return json.dumps({"ok": False, "erro": str(e)}, ensure_ascii=False)
    except Exception as e:  # erro inesperado: a tela mostra e o detalhe fica para o suporte
        return json.dumps(
            {"ok": False, "erro": "O aplicativo encontrou um erro inesperado.", "detalhe": f"{type(e).__name__}: {e}",
             "rastro": traceback.format_exc()[-1500:]}, ensure_ascii=False,
        )


def pfx_de_demonstracao(cnpj: str, titulo: str = "CERTIFICADO DE DEMONSTRACAO") -> bytes:
    """Certificado de mentira (autoassinado), só para a demonstração. Senha: demonstracao."""
    import datetime as _dt
    
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.hazmat.primitives.serialization import pkcs12
    from cryptography.x509.oid import NameOID
    chave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    nome = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"{titulo}:{cnpj}")])
    agora = _dt.datetime.now(_dt.timezone.utc)
    valor = cnpj.encode("ascii")
    cert = (
        x509.CertificateBuilder().subject_name(nome).issuer_name(nome).public_key(chave.public_key())
        .serial_number(x509.random_serial_number()).not_valid_before(agora - _dt.timedelta(days=1))
        .not_valid_after(agora + _dt.timedelta(days=365))
        .add_extension(x509.SubjectAlternativeName([x509.OtherName(x509.ObjectIdentifier("2.16.76.1.3.3"), bytes([0x04, len(valor)]) + valor)]), critical=False)
        .sign(chave, hashes.SHA256())
    )
    pfx = pkcs12.serialize_key_and_certificates(b"demo", chave, cert, None, serialization.BestAvailableEncryption(b"demonstracao"))
    return pfx
