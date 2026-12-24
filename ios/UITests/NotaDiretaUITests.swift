// Conferência no simulador do iPhone, com o aplicativo completo (o programa vai dentro dele):
// abre, carrega o núcleo, mostra Minha empresa e, ao digitar um CNPJ, busca os dados pela
// conexão do próprio aparelho e descobre o regime. O CNPJ usado é o de uma empresa de capital
// aberto, cujo cadastro é público.
import XCTest

final class NotaDiretaUITests: XCTestCase {
    private func foto(_ nome: String) {
        let anexo = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        anexo.name = nome
        anexo.lifetime = .keepAlways
        add(anexo)
    }

    func testOProgramaCompletoAbreEFalaPelaConexaoDoAparelho() throws {
        continueAfterFailure = true
        let app = XCUIApplication()
        app.launch()

        // A primeira abertura carrega o núcleo inteiro e, no simulador, isso é lento. Enquanto carrega,
        // a tela demora a responder às consultas do teste; por isso ele espera parado e consulta pouco.
        sleep(20)
        foto("0-abrindo")
        let empresa = app.webViews.staticTexts["Minha empresa"].firstMatch
        var abriu = false
        for _ in 0..<16 {
            sleep(30)
            if empresa.exists { abriu = true; break }
        }
        foto("1-minha-empresa")
        XCTAssertTrue(abriu, "O programa não abriu dentro do aplicativo.")
        XCTAssertTrue(app.webViews.buttons["Cadastrar certificado"].firstMatch.waitForExistence(timeout: 20), "Falta a opção de cadastrar o certificado, que o Android tem.")

        let cnpj = app.webViews.textFields.firstMatch
        XCTAssertTrue(cnpj.waitForExistence(timeout: 20), "O campo do CNPJ não apareceu.")
        cnpj.tap()
        cnpj.typeText("33000167000101")
        let regime = app.webViews.staticTexts.containing(NSPredicate(format: "label CONTAINS %@", "declaração de")).firstMatch
        let descobriu = regime.waitForExistence(timeout: 60)
        foto("2-regime-descoberto")
        XCTAssertTrue(descobriu, "A busca do CNPJ pela conexão do aparelho não trouxe o regime.")

        app.webViews.buttons["Notas"].firstMatch.tap()
        sleep(3)
        foto("3-notas")
    }
}
