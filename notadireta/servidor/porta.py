"""Porta HTTP do serviço de procuração (biblioteca padrão, sem dependência nova).

Em produção fica atrás de HTTPS: ou com `tls_cert`/`tls_chave` aqui, ou atrás
de um proxy que termina o TLS. A chave do aparelho nunca deve trafegar em HTTP
aberto; o aplicativo recusa endereço que não seja https (fora de 127.0.0.1).
"""
from __future__ import annotations

import json
import logging
import ssl
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from .servico import TAMANHO_MAXIMO, Servico

registro_log = logging.getLogger("notadireta.servidor")
CORPO_MAXIMO = TAMANHO_MAXIMO * 2  # o XML vem compactado e em base64 dentro de um JSON


def _tratador(servico: Servico):
    class Tratador(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "NotaDireta"
        sys_version = ""

        def _atende(self) -> None:
            url = urlsplit(self.path)
            consulta = {k: v[-1] for k, v in parse_qs(url.query).items()}
            try:
                tamanho = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                tamanho = -1
            if tamanho < 0 or tamanho > CORPO_MAXIMO:
                self.close_connection = True   # o corpo não é lido: a conexão não pode ser reaproveitada
                return self._responde(413, {"erro": "pedido_invalido", "texto": "Pedido grande demais.", "mensagens": []})
            corpo = self.rfile.read(tamanho) if tamanho else b""
            status, dado = servico.atender(self.command, url.path, consulta, corpo, self.headers.get("Authorization") or "")
            self._responde(status, dado)

        def _responde(self, status: int, dado: dict) -> None:
            corpo = json.dumps(dado, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(corpo)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(corpo)

        do_GET = do_POST = do_DELETE = _atende

        def log_message(self, formato, *args):  # sem chave de aparelho nem corpo no registro
            registro_log.info("%s %s", self.address_string(), formato % args)

    return Tratador


def servir(servico: Servico, endereco: str = "127.0.0.1", porta: int = 8444,
           tls_cert: str | None = None, tls_chave: str | None = None) -> ThreadingHTTPServer:
    """Cria o servidor (não bloqueia: chame `serve_forever()` no retorno)."""
    servidor = ThreadingHTTPServer((endereco, porta), _tratador(servico))
    servidor.daemon_threads = True
    if tls_cert:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ctx.load_cert_chain(tls_cert, tls_chave)
        servidor.socket = ctx.wrap_socket(servidor.socket, server_side=True)
    return servidor
