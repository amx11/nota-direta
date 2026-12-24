// Conferência no simulador do iPhone: o programa abre de verdade no motor do Safari (WKWebView),
// carrega o Python, desenha a tela e troca de aba. Usa a demonstração servida na própria máquina
// de teste (endereço em ND_ENDERECO), então não depende do site nem de conta.
import XCTest

final class NotaDiretaUITests: XCTestCase {
    private func foto(_ nome: String) {
        let anexo = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        anexo.name = nome
        anexo.lifetime = .keepAlways
        add(anexo)
    }

    func testAbreOProgramaNoMotorDoSafari() throws {
        let app = XCUIApplication()
        app.launchArguments = ["-endereco", ProcessInfo.processInfo.environment["ND_ENDERECO"] ?? "http://localhost:8770/"]
        app.launch()

        // A primeira abertura baixa o Python inteiro: pode levar mais de um minuto no simulador.
        let nota = app.webViews.staticTexts["Nova nota"].firstMatch
        let abriu = nota.waitForExistence(timeout: 300)
        foto("1-nova-nota")
        XCTAssertTrue(abriu, "O programa não abriu no motor do Safari (WKWebView).")
        XCTAssertTrue(app.webViews.staticTexts["Empresa de Exemplo (demonstração)"].firstMatch.waitForExistence(timeout: 20), "A empresa de exemplo não apareceu.")

        app.webViews.buttons["Empresa"].firstMatch.tap()
        let empresa = app.webViews.staticTexts["Minha empresa"].firstMatch.waitForExistence(timeout: 30)
        foto("2-minha-empresa")
        XCTAssertTrue(empresa, "A aba Empresa não abriu.")

        app.webViews.buttons["Notas"].firstMatch.tap()
        sleep(3)
        foto("3-notas")
    }
}
