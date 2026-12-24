// Aplicativo de iPhone do Nota Direta.
//
// É o mesmo programa do Android: a mesma tela e o mesmo núcleo, que vão DENTRO do aplicativo
// (pasta "programa", montada por ferramentas/publicar_web.py). O aplicativo os entrega à tela por
// um endereço próprio (notadireta://app/) e oferece ao núcleo o que só o aparelho pode fazer:
//   /__nativo/http     conexão com o governo apresentando o certificado digital da empresa
//   /__nativo/cofre    proteção do certificado guardado, com chave que fica no cofre do iPhone
//   /__nativo/arquivo  abrir ou compartilhar o PDF e o XML da nota
//   /__nativo/copiar   copiar um texto
//   /__nativo/diario   anotar o andamento e os erros da abertura
// O núcleo chama esses endereços de dentro do próprio programa (web/inicio_ios.py).
import CryptoKit
import SwiftUI
import UIKit
import WebKit

@main
struct NotaDiretaApp: App {
    var body: some Scene {
        WindowGroup {
            // A tela cuida das margens do entalhe e do indicador de início (viewport-fit=cover).
            Tela().ignoresSafeArea()
        }
    }
}

struct Tela: UIViewRepresentable {
    static let esquema = "notadireta"
    /// Com `-autoteste` na linha de comando (conferência automática no simulador), o programa
    /// roda uma verificação de si mesmo depois de abrir e anota o resultado no diário.
    static let inicio = URL(string: "notadireta://app/index.html" + (CommandLine.arguments.contains("-autoteste") ? "?autoteste=1" : ""))!

    func makeCoordinator() -> Guia { Guia() }

    func makeUIView(context: Context) -> WKWebView {
        let cfg = WKWebViewConfiguration()
        cfg.websiteDataStore = .default()   // os dados do programa ficam guardados entre uma abertura e outra
        cfg.setURLSchemeHandler(Programa(), forURLScheme: Tela.esquema)
        let tela = WKWebView(frame: .zero, configuration: cfg)
        tela.navigationDelegate = context.coordinator
        tela.uiDelegate = context.coordinator
        tela.scrollView.contentInsetAdjustmentBehavior = .never
        tela.isOpaque = false
        tela.backgroundColor = UIColor(red: 0.93, green: 0.95, blue: 0.97, alpha: 1)
        tela.load(URLRequest(url: Tela.inicio))
        return tela
    }

    func updateUIView(_ uiView: WKWebView, context: Context) {}

    final class Guia: NSObject, WKNavigationDelegate, WKUIDelegate {
        /// Endereço de fora (o portal da Receita, por exemplo) abre no navegador do aparelho.
        func webView(_ webView: WKWebView, decidePolicyFor acao: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
            if let url = acao.request.url, let quadro = acao.targetFrame, quadro.isMainFrame, url.scheme == "https" || url.scheme == "http" {
                UIApplication.shared.open(url)
                decisionHandler(.cancel)
                return
            }
            decisionHandler(.allow)
        }

        func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration, for acao: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
            if let url = acao.request.url, url.scheme == "https" || url.scheme == "http" { UIApplication.shared.open(url) }
            return nil
        }
    }
}

// MARK: - o programa e a ponte com o aparelho

final class Programa: NSObject, WKURLSchemeHandler {
    private var paradas = Set<ObjectIdentifier>()
    private static let tipos: [String: String] = [
        "html": "text/html; charset=utf-8", "js": "text/javascript; charset=utf-8", "mjs": "text/javascript; charset=utf-8",
        "css": "text/css; charset=utf-8", "json": "application/json", "svg": "image/svg+xml", "png": "image/png",
        "ttf": "font/ttf", "zip": "application/zip", "wasm": "application/wasm", "txt": "text/plain; charset=utf-8",
    ]

    func webView(_ webView: WKWebView, start tarefa: WKURLSchemeTask) {
        guard let url = tarefa.request.url else { responde(tarefa, 400, "text/plain", Data()); return }
        let caminho = url.path
        if caminho.hasPrefix("/__nativo/") {
            nativo(String(caminho.dropFirst("/__nativo/".count)), tarefa)
            return
        }
        let relativo = (caminho.isEmpty || caminho == "/") ? "index.html" : String(caminho.dropFirst())
        guard !relativo.contains(".."), let base = Bundle.main.resourceURL?.appendingPathComponent("programa"),
              let dados = try? Data(contentsOf: base.appendingPathComponent(relativo)) else {
            responde(tarefa, 404, "text/plain; charset=utf-8", Data("não encontrado".utf8))
            return
        }
        responde(tarefa, 200, Programa.tipos[(relativo as NSString).pathExtension.lowercased()] ?? "application/octet-stream", dados)
    }

    func webView(_ webView: WKWebView, stop tarefa: WKURLSchemeTask) {
        paradas.insert(ObjectIdentifier(tarefa))
    }

    /// Sempre na fila principal: a tela pode desistir do pedido, e responder a um pedido encerrado derruba o aplicativo.
    private func responde(_ tarefa: WKURLSchemeTask, _ status: Int, _ tipo: String, _ dados: Data) {
        DispatchQueue.main.async {
            if self.paradas.remove(ObjectIdentifier(tarefa)) != nil { return }
            guard let url = tarefa.request.url, let resposta = HTTPURLResponse(url: url, statusCode: status, httpVersion: "HTTP/1.1", headerFields: [
                "Content-Type": tipo, "Content-Length": String(dados.count), "Cache-Control": "no-store",
            ]) else { return }
            tarefa.didReceive(resposta)
            tarefa.didReceive(dados)
            tarefa.didFinish()
        }
    }

    private func respondeJSON(_ tarefa: WKURLSchemeTask, _ objeto: [String: Any]) {
        responde(tarefa, 200, "application/json", (try? JSONSerialization.data(withJSONObject: objeto)) ?? Data("{}".utf8))
    }

    /// O pedido do núcleo, em JSON. Há versões do iOS que não entregam o corpo do pedido a este
    /// tipo de endereço; por isso o núcleo manda o mesmo conteúdo também num cabeçalho.
    private func pedido(_ tarefa: WKURLSchemeTask) -> [String: Any] {
        var bruto = tarefa.request.httpBody
        if bruto == nil, let fluxo = tarefa.request.httpBodyStream {
            var dados = Data()
            fluxo.open()
            let tamanho = 65536
            let pedaco = UnsafeMutablePointer<UInt8>.allocate(capacity: tamanho)
            while fluxo.hasBytesAvailable {
                let lidos = fluxo.read(pedaco, maxLength: tamanho)
                if lidos <= 0 { break }
                dados.append(pedaco, count: lidos)
            }
            pedaco.deallocate()
            fluxo.close()
            bruto = dados
        }
        if bruto == nil || bruto!.isEmpty, let reserva = tarefa.request.value(forHTTPHeaderField: "X-ND-Pedido") {
            bruto = Data(base64Encoded: reserva)
        }
        guard let dados = bruto, let objeto = try? JSONSerialization.jsonObject(with: dados) as? [String: Any] else { return [:] }
        return objeto
    }

    private func nativo(_ acao: String, _ tarefa: WKURLSchemeTask) {
        let p = pedido(tarefa)
        switch acao {
        case "http":
            Rede.pedir(p) { resposta in self.respondeJSON(tarefa, resposta) }
        case "cofre/proteger", "cofre/revelar":
            guard let dados = Data(base64Encoded: p["dados"] as? String ?? "") else { respondeJSON(tarefa, ["erro": "pedido"]); return }
            let saida = acao.hasSuffix("proteger") ? Cofre.proteger(dados) : Cofre.revelar(dados)
            respondeJSON(tarefa, saida.map { ["dados": $0.base64EncodedString()] } ?? ["erro": "cofre"])
        case "arquivo":
            guard let dados = Data(base64Encoded: p["dados"] as? String ?? ""), let nome = p["nome"] as? String, !nome.contains("/") else { respondeJSON(tarefa, ["erro": "pedido"]); return }
            let destino = FileManager.default.temporaryDirectory.appendingPathComponent(nome)
            do { try dados.write(to: destino, options: .atomic) } catch { respondeJSON(tarefa, ["erro": "arquivo"]); return }
            DispatchQueue.main.async {
                let folha = UIActivityViewController(activityItems: [destino], applicationActivities: nil)
                let cena = UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first
                let raiz = cena?.windows.first(where: { $0.isKeyWindow })?.rootViewController
                folha.popoverPresentationController?.sourceView = raiz?.view   // iPad
                raiz?.present(folha, animated: true)
            }
            respondeJSON(tarefa, [:])
        case "diario":
            // Andamento e erros da abertura, gravados num arquivo do aplicativo: é o que permite saber,
            // sem olhar a tela, até onde o programa chegou (a conferência automática lê este arquivo).
            let linha = ISO8601DateFormatter().string(from: Date()) + "  " + (p["texto"] as? String ?? "") + "\n"
            if let pasta = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask).first {
                let arquivo = pasta.appendingPathComponent("diario.txt")
                if let escrita = try? FileHandle(forWritingTo: arquivo) { escrita.seekToEndOfFile(); escrita.write(Data(linha.utf8)); try? escrita.close() }
                else { try? Data(linha.utf8).write(to: arquivo) }
            }
            respondeJSON(tarefa, [:])
        case "copiar":
            DispatchQueue.main.async { UIPasteboard.general.string = p["texto"] as? String ?? "" }
            respondeJSON(tarefa, [:])
        default:
            responde(tarefa, 404, "application/json", Data("{\"erro\":\"desconhecido\"}".utf8))
        }
    }
}

// MARK: - conexão com o governo (e com os outros serviços) pelo aparelho

/// Apresenta o certificado digital quando o servidor pede, inclusive no meio da conexão.
final class ComCertificado: NSObject, URLSessionTaskDelegate {
    let credencial: URLCredential?
    init(_ credencial: URLCredential?) { self.credencial = credencial }

    func urlSession(_ session: URLSession, task: URLSessionTask, didReceive desafio: URLAuthenticationChallenge,
                    completionHandler: @escaping (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
        if desafio.protectionSpace.authenticationMethod == NSURLAuthenticationMethodClientCertificate, let c = credencial {
            completionHandler(.useCredential, c)
        } else {
            completionHandler(.performDefaultHandling, nil)
        }
    }

    func urlSession(_ session: URLSession, didReceive desafio: URLAuthenticationChallenge,
                    completionHandler: @escaping (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
        if desafio.protectionSpace.authenticationMethod == NSURLAuthenticationMethodClientCertificate, let c = credencial {
            completionHandler(.useCredential, c)
        } else {
            completionHandler(.performDefaultHandling, nil)
        }
    }
}

enum Rede {
    /// `p`: metodo, url, corpo (base64), cabecalhos e, quando a conexão leva certificado, p12 (base64) e senha.
    static func pedir(_ p: [String: Any], _ fim: @escaping ([String: Any]) -> Void) {
        guard let url = URL(string: p["url"] as? String ?? ""), url.scheme == "https" else { fim(["erro": "pedido", "texto": "endereço inválido"]); return }
        var credencial: URLCredential?
        if let p12 = Data(base64Encoded: p["p12"] as? String ?? ""), !p12.isEmpty {
            var itens: CFArray?
            let opcoes = [kSecImportExportPassphrase as String: p["senha"] as? String ?? ""] as CFDictionary
            guard SecPKCS12Import(p12 as CFData, opcoes, &itens) == errSecSuccess, let lista = itens as? [[String: Any]],
                  let identidade = lista.first?[kSecImportItemIdentity as String] else { fim(["erro": "certificado", "texto": "o aparelho não conseguiu abrir o certificado"]); return }
            credencial = URLCredential(identity: identidade as! SecIdentity, certificates: nil, persistence: .forSession)
        }
        let cfg = URLSessionConfiguration.ephemeral
        cfg.timeoutIntervalForRequest = 60
        cfg.timeoutIntervalForResource = 90
        cfg.tlsMinimumSupportedProtocolVersion = .TLSv12
        // O servidor de emissão do governo pede o certificado no meio da conexão (renegociação), que só existe até o TLS 1.2.
        if credencial != nil { cfg.tlsMaximumSupportedProtocolVersion = .TLSv12 }
        let sessao = URLSession(configuration: cfg, delegate: ComCertificado(credencial), delegateQueue: nil)
        var pedido = URLRequest(url: url)
        pedido.httpMethod = p["metodo"] as? String ?? "GET"
        for (nome, valor) in p["cabecalhos"] as? [String: String] ?? [:] { pedido.setValue(valor, forHTTPHeaderField: nome) }
        if let corpo = Data(base64Encoded: p["corpo"] as? String ?? ""), !corpo.isEmpty { pedido.httpBody = corpo }
        sessao.dataTask(with: pedido) { dados, resposta, erro in
            defer { sessao.finishTasksAndInvalidate() }
            if let erro = erro as NSError? {
                let tipo = erro.code == NSURLErrorTimedOut ? "tempo" : (erro.code <= NSURLErrorSecureConnectionFailed && erro.code >= NSURLErrorClientCertificateRequired ? "tls" : "conexao")
                fim(["erro": tipo, "texto": erro.localizedDescription])
                return
            }
            let http = resposta as? HTTPURLResponse
            fim(["status": http?.statusCode ?? 0, "corpo": (dados ?? Data()).base64EncodedString()])
        }.resume()
    }
}

// MARK: - cofre

/// Protege o certificado guardado com uma chave que só existe no cofre deste aparelho.
enum Cofre {
    private static let servico = "com.notadireta.app.cofre"

    private static func chave() -> SymmetricKey? {
        let busca: [String: Any] = [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: servico,
                                    kSecAttrAccount as String: "chave", kSecReturnData as String: true]
        var achado: CFTypeRef?
        if SecItemCopyMatching(busca as CFDictionary, &achado) == errSecSuccess, let dados = achado as? Data { return SymmetricKey(data: dados) }
        let nova = SymmetricKey(size: .bits256)
        let dados = nova.withUnsafeBytes { Data($0) }
        let item: [String: Any] = [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: servico, kSecAttrAccount as String: "chave",
                                   kSecValueData as String: dados, kSecAttrAccessible as String: kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly]
        return SecItemAdd(item as CFDictionary, nil) == errSecSuccess ? nova : nil
    }

    static func proteger(_ dados: Data) -> Data? {
        guard let k = chave(), let caixa = try? AES.GCM.seal(dados, using: k) else { return nil }
        return caixa.combined
    }

    static func revelar(_ dados: Data) -> Data? {
        guard let k = chave(), let caixa = try? AES.GCM.SealedBox(combined: dados) else { return nil }
        return try? AES.GCM.open(caixa, using: k)
    }
}
