// Aplicativo de iPhone do Nota Direta.
//
// É uma casca: abre, em tela cheia, a versão do navegador com conta (https://nfdireta.com/app/),
// que é o mesmo programa do Android rodando no motor do Safari. A nota sai pelo serviço de emissão
// do site. Em relação a abrir no Safari, a casca dá ícone próprio, tela cheia e dados que o iPhone
// não apaga por falta de uso.
import SwiftUI
import WebKit

@main
struct NotaDiretaApp: App {
    var body: some Scene {
        WindowGroup {
            // A página cuida das margens do entalhe e do indicador de início (viewport-fit=cover).
            Tela().ignoresSafeArea()
        }
    }
}

struct Tela: UIViewRepresentable {
    /// Endereço do programa. A conferência automática passa outro com `-endereco http://...`.
    static let endereco: URL = {
        let args = CommandLine.arguments
        if let i = args.firstIndex(of: "-endereco"), i + 1 < args.count, let u = URL(string: args[i + 1]) { return u }
        return URL(string: "https://nfdireta.com/app/")!
    }()

    func makeCoordinator() -> Guia { Guia() }

    func makeUIView(context: Context) -> WKWebView {
        let cfg = WKWebViewConfiguration()
        cfg.websiteDataStore = .default()   // a sessão e os dados ficam guardados entre uma abertura e outra
        let tela = WKWebView(frame: .zero, configuration: cfg)
        tela.navigationDelegate = context.coordinator
        tela.uiDelegate = context.coordinator
        tela.scrollView.contentInsetAdjustmentBehavior = .never
        tela.isOpaque = false
        tela.backgroundColor = UIColor(red: 0.93, green: 0.95, blue: 0.97, alpha: 1)
        tela.load(URLRequest(url: Tela.endereco))
        return tela
    }

    func updateUIView(_ uiView: WKWebView, context: Context) {}

    final class Guia: NSObject, WKNavigationDelegate, WKUIDelegate {
        /// Endereço de fora (o portal da Receita, por exemplo) abre no Safari; o programa fica aqui dentro.
        func webView(_ webView: WKWebView, decidePolicyFor acao: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
            if let url = acao.request.url, let quadro = acao.targetFrame, quadro.isMainFrame,
               url.scheme == "https" || url.scheme == "http", url.host != Tela.endereco.host {
                UIApplication.shared.open(url)
                decisionHandler(.cancel)
                return
            }
            decisionHandler(.allow)
        }

        /// Pedido de janela nova (window.open): vai para o Safari.
        func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration, for acao: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
            if let url = acao.request.url, url.scheme == "https" || url.scheme == "http" { UIApplication.shared.open(url) }
            return nil
        }

        func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
            let pagina = """
            <!doctype html><html lang="pt-BR"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
            <body style="margin:0;padding:48px 28px;font-family:-apple-system,sans-serif;background:#EEF3F8;color:#16233F">
            <h1 style="font-size:26px">Sem conexão</h1>
            <p style="font-size:17px;line-height:1.5">O Nota Direta precisa de internet para abrir e para enviar as notas. Confira a conexão e tente de novo.</p>
            <p><a href="\(Tela.endereco.absoluteString)" style="display:inline-block;margin-top:12px;padding:14px 22px;border-radius:12px;background:#1F3FA6;color:#fff;font-weight:700;text-decoration:none">Tentar de novo</a></p>
            </body></html>
            """
            webView.loadHTMLString(pagina, baseURL: nil)
        }
    }
}
