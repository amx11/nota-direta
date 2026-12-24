"""Emissão: junta os dados, confere, assina, envia e guarda o resultado.

Cuidado central: uma nota enviada sem resposta pode ter sido gerada. Antes de
qualquer reenvio o programa pergunta ao governo, pelo identificador da DPS, se
a nota existe; assim não nasce nota em dobro.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

from . import assinatura, banco as B, dps, eventos, marca, nfse, presumido, real, reforma, sefin, simples, tabelas
from . import remoto
from .certificado import Certificado, CertificadoErro, abrir_guardado, conferir_para_emitente, desproteger, proteger
from .documentos import limpa_documento, tipo_documento


@dataclass
class Resultado:
    ok: bool
    situacao: str = ""
    nota_id: int | None = None
    chave: str = ""
    numero_nfse: str = ""
    texto: str = ""                    # resumo para mostrar ao usuário
    mensagens: list[str] = field(default_factory=list)       # motivos do governo
    problemas: list[dps.Problema] = field(default_factory=list)  # conferência local


# O que fazer diante das rejeições mais comuns (códigos do Anexo I, aba de regras
# de negócio). O texto do governo diz o que está errado; este diz onde corrigir.
DICAS = {
    "E0160": "Em Minha empresa, troque o regime para o que consta hoje no cadastro do Simples Nacional (MEI, Simples ou Lucro Presumido).",
    "E0041": "Em Minha empresa, a cidade tem de ser a do endereço que consta no cadastro do CNPJ.",
    "E0084": "Em Minha empresa, a cidade tem de ser a do endereço que consta no cadastro do CNPJ.",
    "E0037": "A cidade da empresa não está no sistema nacional da NFS-e. Confira a cidade em Minha empresa.",
    "E0039": "A prefeitura da sua cidade ainda não liberou o emissor nacional para este tipo de empresa. Consulte a prefeitura.",
    "E0116": "A prefeitura exige a inscrição municipal: informe em Minha empresa.",
    "E0010": "Em Minha empresa, use uma série entre 1 e 49999.",
    "E0008": "O relógio deste computador está adiantado. Acerte a data e a hora do Windows e envie de novo.",
    "E0015": "A data do serviço não pode ser depois de hoje.",
    "E0006": "O ambiente (teste ou produção) não confere. Salve de novo a página Minha empresa e reenvie.",
    "E0714": "O governo não aceitou a assinatura. Em Minha empresa, nas opções técnicas, troque o algoritmo para SHA-1 e reenvie.",
    "E0715": "O certificado digital está vencido, revogado ou não pôde ser conferido. Veja a validade em Minha empresa.",
    "E0716": "O certificado não é do padrão ICP-Brasil aceito (e-CNPJ ou e-CPF A1).",
    "E0718": "O certificado não pertence a esta empresa. Use o e-CNPJ da empresa, o e-CPF do titular (MEI) ou do responsável legal, ou cadastre procuração no Portal de Serviços da Receita.",
    "E1235": "O formato da nota mudou no governo. Verifique se há versão nova do programa; nas opções técnicas de Minha empresa há a chave dos campos novos do Simples.",
    "E0322": "Escolha o código NBS do serviço em Mais opções.",
    "E0316": "O código NBS não vale mais. Escolha outro em Mais opções.",
    "E0855": "A nota precisa da classificação do IBS/CBS. Escolha o serviço de novo para o programa preencher.",
    "E0860": "Falta o tipo de operação. Escolha o serviço de novo e confira \"Como foi prestado\".",
    "E0235": "Cliente com CNPJ precisa do endereço completo.",
    "E0239": "Para este serviço o cliente precisa de CPF ou CNPJ e endereço completo.",
    "E0241": "Para este serviço o cliente precisa de CPF ou CNPJ e endereço completo.",
    "E0244": "A cidade do endereço do cliente tem de ser a do cadastro do CNPJ dele. Use \"Buscar dados do CNPJ\".",
    "E0245": "A cidade do endereço do cliente tem de ser a do cadastro do CPF dele na Receita.",
    "E0653": "O CEP do cliente não pertence à cidade informada. Confira o CEP.",
    "E0190": "O CNPJ do cliente não existe no cadastro da Receita. Confira os números.",
    "E0207": "O CPF do cliente não existe no cadastro da Receita. Confira os números.",
    "E0312": "A prefeitura da cidade do serviço não aceita este código de serviço. Procure outro código que descreva o que foi feito.",
    "E0621": "Com ISS retido é preciso informar a alíquota do ISS em Mais opções.",
    "E0617": "A cidade está ativa no sistema nacional e já tem a alíquota cadastrada. Em Mais opções, desmarque \"Informar a alíquota do ISS na nota\" e emita de novo.",
    "E0619": "A cidade não está ativa no sistema nacional. Em Mais opções, marque \"Informar a alíquota do ISS na nota\" e emita de novo.",
    "E0713": "Em Minha empresa, confira o regime e as alíquotas de ISS, PIS e COFINS.",
}


def dicas_para(mensagens: list[str]) -> list[str]:
    """Orientações para os códigos de rejeição presentes nas mensagens, sem repetir."""
    saida = []
    for m in mensagens:
        codigo = (m or "").strip().split(" ", 1)[0]
        dica = DICAS.get(codigo)
        if dica and dica not in saida:
            saida.append(dica)
    return saida


def sugestao_fiscal(codigo_servico: str) -> dict:
    """Classificação sugerida para o serviço, tirada das tabelas oficiais
    (Anexo VIII): primeira NBS, primeiro indicador de operação válido para nota
    de serviço, primeira classificação tributária e atividade do Simples."""
    nbs = tabelas.nbs_do_servico(codigo_servico)
    validos = [c for c in tabelas.indops_do_servico(codigo_servico) if tabelas.indops().get(c, {}).get("nfse")]
    classes = tabelas.classificacoes_do_servico(codigo_servico)
    ativ = [a for a in tabelas.atividades_sn(codigo_servico) if a[0].upper() != "IMP"]
    cclass = classes[0][0] if classes else "000001"
    return {
        "nbs": nbs[0][0] if nbs else "",
        "ind_op": validos[0] if validos else "",
        "cclass": cclass,
        "cst": cclass[:3],
        "ativ_sn": ativ[0][0] if ativ else "",
    }


class Emissor:
    def __init__(self, banco: B.Banco, cert: Certificado | None = None, cliente: sefin.Cliente | None = None,
                 transporte: sefin.Transporte | None = None, transporte_remoto: sefin.Transporte | None = None):
        self.banco = banco
        # Como chegar ao serviço de procuração. Vazio = HTTPS normal; testes e a
        # demonstração ligam direto a um serviço na mesma memória.
        self._transporte_remoto = transporte_remoto
        self._cert = cert
        self._cliente = cliente
        # Quem leva as mensagens ao governo. Vazio = conexão normal. A demonstração
        # no navegador informa um governo simulado, porque de lá não há como
        # apresentar o certificado ao servidor.
        self._transporte = transporte

    # --- dependências -------------------------------------------------------------
    def certificado(self) -> Certificado:
        if self._cert is None:
            self._cert = abrir_guardado()
        return self._cert

    def trocar_certificado(self, cert: Certificado | None) -> None:
        self._cert = cert
        self._cliente = None

    # --- emissão por procuração: sem certificado no aparelho -------------------------
    def por_procuracao(self) -> bool:
        return self.banco.ler("modo_emissao", "certificado") == "procuracao"

    def vinculo(self) -> dict | None:
        v = self.banco.ler("vinculo")
        return v if isinstance(v, dict) and v.get("chave") and v.get("endereco") else None

    def vincular(self, endereco: str, chave: str, cnpj: str, procurador: dict) -> None:
        """Guarda a chave do aparelho, protegida pelo cofre (a mesma proteção do certificado)."""
        import base64

        self.banco.gravar("vinculo", {
            "endereco": remoto.confere_endereco(endereco), "cnpj": limpa_documento(cnpj), "procurador": procurador,
            "chave": base64.b64encode(proteger(chave.encode("utf-8"))).decode("ascii"),
        })
        self._cliente = None

    def desvincular(self) -> None:
        self.banco.gravar("vinculo", None)
        self._cliente = None

    def cliente(self, ambiente: str | None = None):
        ambiente = ambiente or self.banco.ambiente()
        if self.por_procuracao():
            v = self.vinculo()
            if v is None:
                raise remoto.VinculoErro("Este aparelho não está vinculado ao serviço de emissão. Faça o vínculo em Minha empresa.")
            if not isinstance(self._cliente, remoto.ClienteRemoto) or self._cliente.ambiente != ambiente:
                import base64

                chave = desproteger(base64.b64decode(v["chave"])).decode("utf-8")
                self._cliente = remoto.ClienteRemoto(v["endereco"], chave, ambiente, self._transporte_remoto)
            return self._cliente
        if self._cliente is None or self._cliente.ambiente != ambiente or isinstance(self._cliente, remoto.ClienteRemoto):
            self._cliente = sefin.Cliente(
                self.certificado(), ambiente, enderecos=self.banco.ler(f"enderecos_{ambiente}"), transporte=self._transporte,
            )
        return self._cliente

    def leiaute(self) -> dps.Leiaute:
        return dps.Leiaute(simples_r4=bool(self.banco.ler("leiaute_simples_r4", False)))

    def perfil_assinatura(self) -> str:
        perfil = str(self.banco.ler("assinatura", "sha256"))
        return perfil if perfil in assinatura.PERFIS else "sha256"

    # --- preparação ---------------------------------------------------------------
    def nova_nota(self) -> dps.Nota:
        nota = dps.Nota()
        em = self.banco.emitente()
        if em is not None:
            nota.emitente = em
        nota.ambiente = self.banco.ambiente()
        nota.competencia = dt.date.today()
        return nota

    def calculo_simples(self, codigo_servico: str, ativ_sn: str = "") -> simples.Calculo | None:
        """Alíquota efetiva do Simples para o serviço, com o faturamento informado
        em "Minha empresa". None quando não dá para calcular (motivo em SimplesErro)."""
        rbt12 = self.banco.ler("rbt12")
        if rbt12 is None:
            return None
        folha = self.banco.ler("folha12")
        ativ = ativ_sn or sugestao_fiscal(codigo_servico)["ativ_sn"]
        if not ativ:
            return None
        return simples.calcular_para_atividade(ativ, Decimal(rbt12), None if folha is None else Decimal(folha))

    def completar(self, nota: dps.Nota) -> None:
        """Preenche o que o usuário não precisa saber: classificação fiscal do
        serviço e percentual de tributos do Simples."""
        sv, tr = nota.servico, nota.trib
        if sv.codigo:
            sug = sugestao_fiscal(sv.codigo)
            sv.nbs = sv.nbs or sug["nbs"]
            tr.ind_op = tr.ind_op or sug["ind_op"]
            if not tr.cclass or tr.cclass == "000001":
                tr.cclass, tr.cst = sug["cclass"], sug["cst"]
            sv.ativ_sn = sv.ativ_sn or sug["ativ_sn"]
        if nota.emitente.regime == dps.SIMPLES:
            if tr.perc_tributos_sn is None or (tr.retencao_iss != "1" and tr.aliquota_iss is None):
                try:
                    calc = self.calculo_simples(sv.codigo, sv.ativ_sn)
                except simples.SimplesErro:
                    calc = None
                if calc is not None:
                    if tr.perc_tributos_sn is None:
                        tr.perc_tributos_sn = calc.efetiva
                    if tr.retencao_iss != "1" and tr.aliquota_iss is None and calc.iss_efetivo is not None:
                        tr.aliquota_iss = calc.iss_efetivo
        elif nota.emitente.regime in dps.FORA_DO_SIMPLES:
            # Fora do Simples: alíquotas da empresa e percentual aproximado de tributos.
            em = nota.emitente
            tr.perc_tributos_sn = None
            if not reforma.tem_pis_cofins(nota.competencia):
                # PIS e COFINS extintos em 01/01/2027: a nota não leva nem as alíquotas da empresa.
                tr.aliq_pis = tr.aliq_cofins = None
                pis = cofins = Decimal("0")
            else:
                if tr.aliq_pis is None and tr.aliq_cofins is None:
                    tr.aliq_pis, tr.aliq_cofins = em.aliq_pis, em.aliq_cofins
                pis, cofins = tr.aliq_pis, tr.aliq_cofins
            if tr.perc_trib_fed is None:
                # Presumido: PIS, COFINS, IRPJ e CSLL presumidos. Real: só PIS e COFINS (ver notadireta/real.py).
                # A CBS e o IBS não entram: vêm destacados no grupo próprio, calculado pelo governo.
                tr.perc_trib_fed = (real if em.regime == dps.REAL else presumido).federal(pis, cofins)
            if tr.perc_trib_mun is None:
                iss = tr.aliquota_iss if tr.aliquota_iss is not None else em.aliq_iss
                tr.perc_trib_mun = iss if (iss is not None and tr.trib_issqn == "1") else (Decimal("0") if tr.trib_issqn != "1" else None)
        else:
            tr.perc_tributos_sn = None

    def conferir(self, nota: dps.Nota) -> list[dps.Problema]:
        problemas = dps.validar(nota, self.leiaute())
        if self.por_procuracao():
            v = self.vinculo()
            if v is None:
                problemas.append(dps.Problema("Vínculo", "Para emitir sem certificado, faça o vínculo em Minha empresa."))
            elif v.get("cnpj") != limpa_documento(nota.emitente.documento):
                problemas.append(dps.Problema("Vínculo", "O vínculo deste aparelho é de outro CNPJ. Refaça o vínculo em Minha empresa."))
            return problemas
        try:
            cert = self.certificado()
        except CertificadoErro as e:
            problemas.append(dps.Problema("Certificado digital", str(e)))
        else:
            for aviso in conferir_para_emitente(cert, nota.emitente.documento, nota.emitente.regime == dps.MEI):
                vencido = cert.vencido()
                problemas.append(dps.Problema("Certificado digital", aviso, "E0718", aviso=not vencido))
        return problemas

    def salvar_rascunho(self, nota: dps.Nota, ident: int | None = None) -> int:
        if ident is None and nota.numero < 1:
            nota.numero = self.banco.proximo_numero(nota.ambiente, nota.emitente.serie or "1")
        return self.banco.salvar_nota(nota, B.RASCUNHO, ident)

    # --- emissão ------------------------------------------------------------------
    def emitir(self, nota: dps.Nota, ident: int | None = None) -> Resultado:
        """Emite a nota. `ident` é o registro já salvo (rascunho ou recusada) a reaproveitar."""
        registro = self.banco.nota(ident) if ident is not None else None
        if registro and registro["situacao"] in (B.AUTORIZADA, B.CANCELADA):
            return Resultado(False, registro["situacao"], ident, texto="Esta nota já foi emitida.")
        if registro and registro["situacao"] in (B.ENVIANDO, B.INCERTA):
            return self.resolver(ident)

        nota.ambiente = self.banco.ambiente()
        nota.emissao = dps.agora_para_emissao()
        if nota.competencia is None:
            nota.competencia = nota.emissao.date()
        if registro and registro["ambiente"] == nota.ambiente and registro["serie"] == str(int(nota.emitente.serie or "1")):
            nota.numero = registro["numero"]
        else:
            if registro:
                ident = None  # mudou ambiente ou série: vira outro registro
            nota.numero = self.banco.proximo_numero(nota.ambiente, nota.emitente.serie or "1")
        self.completar(nota)

        problemas = self.conferir(nota)
        if dps.impeditivos(problemas):
            ident = self.banco.salvar_nota(nota, B.RASCUNHO, ident)
            return Resultado(
                False, B.RASCUNHO, ident, problemas=problemas,
                texto="Há dados para corrigir antes de enviar. A nota ficou salva como rascunho.",
            )

        raiz = dps.montar(nota, self.leiaute())
        id_dps = raiz[0].get("Id")
        try:
            if not self.por_procuracao():   # por procuração quem assina é o serviço
                assinatura.assinar(raiz, id_dps, self.certificado(), self.perfil_assinatura())
        except (CertificadoErro, assinatura.AssinaturaErro) as e:
            ident = self.banco.salvar_nota(nota, B.RASCUNHO, ident)
            return Resultado(False, B.RASCUNHO, ident, texto=f"Não foi possível assinar a nota: {e}")
        falhas = dps.conferir_esquema(raiz)
        if falhas:
            ident = self.banco.salvar_nota(nota, B.RASCUNHO, ident)
            return Resultado(
                False, B.RASCUNHO, ident, mensagens=falhas,
                texto="A nota montada não passou na conferência do formato oficial. Nada foi enviado.",
            )
        xml = dps.xml_bytes(raiz)
        ident = self.banco.salvar_nota(
            nota, B.ENVIANDO, ident, id_dps=id_dps, xml_dps=xml, mensagens="", chave="", numero_nfse="",
        )
        return self._enviar(ident, xml, nota)

    def _enviar(self, ident: int, xml: bytes, nota: dps.Nota | None = None) -> Resultado:
        registro = self.banco.nota(ident)
        try:
            emitida = self.cliente(registro["ambiente"]).emitir(xml)
        except sefin.Rejeicao as e:
            if any(m.codigo == "E0014" for m in e.mensagens):
                # O governo diz que esta DPS já virou nota: buscar em vez de recusar.
                return self._buscar_gerada(ident, registro)
            textos = [str(m) for m in e.mensagens] or [str(e)]
            self.banco.atualizar_nota(ident, situacao=B.REJEITADA, mensagens="\n".join(textos))
            return Resultado(False, B.REJEITADA, ident, mensagens=textos, texto="O governo recusou a nota. Veja o motivo, corrija e envie de novo.")
        except sefin.SemConexao as e:
            self.banco.atualizar_nota(ident, situacao=B.INCERTA, mensagens=str(e))
            return Resultado(
                False, B.INCERTA, ident, mensagens=[str(e)],
                texto="Não houve resposta do governo. A nota pode ou não ter sido gerada: use \"Conferir com o governo\" antes de emitir outra.",
            )
        except (sefin.SefinErro, CertificadoErro) as e:
            self.banco.atualizar_nota(ident, situacao=B.REJEITADA, mensagens=str(e))
            return Resultado(False, B.REJEITADA, ident, mensagens=[str(e)], texto="A nota não foi aceita.")
        return self._gravar_autorizada(ident, emitida.xml, emitida.chave, [str(a) for a in emitida.alertas], nota)

    def _gravar_autorizada(self, ident: int, xml_nfse: bytes, chave: str, alertas: list[str], nota: dps.Nota | None = None) -> Resultado:
        try:
            lida = nfse.ler(xml_nfse)
        except ValueError:
            lida = nfse.NfseLida(chave=chave)
        chave = lida.chave or chave
        self.banco.atualizar_nota(
            ident, situacao=B.AUTORIZADA, chave=chave, numero_nfse=lida.numero, xml_nfse=xml_nfse,
            mensagens="\n".join(alertas),
        )
        if nota is None:
            nota = B.nota_de_texto(self.banco.nota(ident)["dados"])
        if nota.tomador.identificado():
            self.banco.salvar_cliente(nota.tomador)
        try:
            self.exportar_xml(ident)
        except OSError:
            pass  # a nota está guardada no banco; a cópia em arquivo é conveniência
        return Resultado(
            True, B.AUTORIZADA, ident, chave=chave, numero_nfse=lida.numero, mensagens=alertas,
            texto=f"Nota nº {lida.numero or '?'} emitida.",
        )

    def _buscar_gerada(self, ident: int, registro: dict) -> Resultado:
        cli = self.cliente(registro["ambiente"])
        chave = cli.chave_da_dps(registro["id_dps"])
        if not chave:
            texto = "O governo informou que esta numeração já foi usada, mas não devolveu a nota. Confira no Portal da NFS-e."
            self.banco.atualizar_nota(ident, situacao=B.INCERTA, mensagens=texto)
            return Resultado(False, B.INCERTA, ident, texto=texto)
        return self._gravar_autorizada(ident, cli.consultar_nfse(chave), chave, [])

    def resolver(self, ident: int) -> Resultado:
        """Para nota sem resposta: pergunta ao governo se ela existe; se existe,
        guarda; se não existe, reenvia a mesma DPS (mesmo número, mesma assinatura)."""
        registro = self.banco.nota(ident)
        if not registro:
            return Resultado(False, texto="Nota não encontrada.")
        if registro["situacao"] not in (B.ENVIANDO, B.INCERTA):
            return Resultado(registro["situacao"] == B.AUTORIZADA, registro["situacao"], ident, registro["chave"], registro["numero_nfse"])
        try:
            cli = self.cliente(registro["ambiente"])
            chave = cli.chave_da_dps(registro["id_dps"])
            if chave:
                return self._gravar_autorizada(ident, cli.consultar_nfse(chave), chave, [])
        except sefin.SemConexao as e:
            return Resultado(False, B.INCERTA, ident, mensagens=[str(e)], texto="Ainda sem resposta do governo. Tente de novo em alguns minutos.")
        except (sefin.SefinErro, CertificadoErro) as e:
            return Resultado(False, B.INCERTA, ident, mensagens=[str(e)], texto="Não foi possível conferir com o governo.")
        return self._enviar(ident, bytes(registro["xml_dps"]))

    # --- cancelamento ---------------------------------------------------------------
    def cancelar(self, ident: int, motivo: str, texto: str) -> Resultado:
        registro = self.banco.nota(ident)
        if not registro or registro["situacao"] != B.AUTORIZADA:
            return Resultado(False, texto="Só é possível cancelar nota emitida.")
        nota = B.nota_de_texto(registro["dados"])
        autor = nota.emitente.documento
        falhas = eventos.conferir_cancelamento(registro["chave"], autor, motivo, texto)
        if falhas:
            return Resultado(False, B.AUTORIZADA, ident, mensagens=falhas, texto="Corrija os dados do cancelamento.")
        raiz = eventos.montar_cancelamento(registro["chave"], autor, motivo, texto, registro["ambiente"])
        try:
            if not self.por_procuracao():
                assinatura.assinar(raiz, raiz[0].get("Id"), self.certificado(), self.perfil_assinatura())
        except (CertificadoErro, assinatura.AssinaturaErro) as e:
            return Resultado(False, B.AUTORIZADA, ident, texto=f"Não foi possível assinar o cancelamento: {e}")
        falhas = eventos.conferir_esquema(raiz)
        if falhas:
            return Resultado(False, B.AUTORIZADA, ident, mensagens=falhas, texto="O pedido de cancelamento não passou na conferência do formato oficial.")
        try:
            xml_evento = self.cliente(registro["ambiente"]).registrar_evento(registro["chave"], dps.xml_bytes(raiz))
        except sefin.Rejeicao as e:
            textos = [str(m) for m in e.mensagens] or [str(e)]
            return Resultado(False, B.AUTORIZADA, ident, mensagens=textos, texto="O governo não aceitou o cancelamento.")
        except (sefin.SefinErro, CertificadoErro) as e:
            return Resultado(False, B.AUTORIZADA, ident, mensagens=[str(e)], texto="O cancelamento não foi registrado.")
        self.banco.atualizar_nota(ident, situacao=B.CANCELADA, xml_evento=xml_evento, mensagens=f"Cancelada: {' '.join(texto.split())}")
        return Resultado(True, B.CANCELADA, ident, registro["chave"], registro["numero_nfse"], texto="Nota cancelada.")

    # --- arquivos ---------------------------------------------------------------------
    def pasta_da_nota(self, registro: dict) -> Path:
        mes = (registro["competencia"] or registro["criada_em"])[:7]
        pasta = marca.pasta_dados() / "notas" / mes
        pasta.mkdir(parents=True, exist_ok=True)
        return pasta

    def nome_base(self, registro: dict) -> str:
        homolog = "TESTE_" if registro["ambiente"] == sefin.HOMOLOGACAO else ""
        return f"{homolog}NFSe_{registro['numero_nfse'] or registro['numero']}_{registro['chave'] or registro['id_dps']}"

    def exportar_xml(self, ident: int, pasta: Path | None = None) -> Path:
        registro = self.banco.nota(ident)
        if not registro or not registro["xml_nfse"]:
            raise FileNotFoundError("Esta nota ainda não tem o XML do governo.")
        destino = (pasta or self.pasta_da_nota(registro)) / f"{self.nome_base(registro)}.xml"
        destino.write_bytes(bytes(registro["xml_nfse"]))
        return destino

    def exportar_pdf(self, ident: int, pasta: Path | None = None) -> Path:
        from . import danfse  # carrega a biblioteca de PDF só quando precisa

        registro = self.banco.nota(ident)
        if not registro or not registro["xml_nfse"]:
            raise FileNotFoundError("Esta nota ainda não tem o XML do governo.")
        destino = (pasta or self.pasta_da_nota(registro)) / f"{self.nome_base(registro)}.pdf"
        destino.write_bytes(danfse.gerar(bytes(registro["xml_nfse"]), cancelada=registro["situacao"] == B.CANCELADA))
        return destino


def resumo_do_tomador(nota: dps.Nota) -> str:
    if not nota.tomador.identificado():
        return "Consumidor não identificado"
    return f"{nota.tomador.nome} ({tipo_documento(nota.tomador.documento)})"
