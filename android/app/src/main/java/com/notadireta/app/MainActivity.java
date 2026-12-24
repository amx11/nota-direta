package com.notadireta.app;

import android.app.Activity;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Context;
import android.content.Intent;
import android.database.Cursor;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.provider.OpenableColumns;
import android.util.Base64;
import android.view.View;
import android.view.WindowInsets;
import android.webkit.JavascriptInterface;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.LinearLayout;

import androidx.core.content.FileProvider;

import com.chaquo.python.PyObject;
import com.chaquo.python.Python;

import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.InputStream;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * Janela única do aplicativo: uma tela em HTML (assets/tela) dentro de um
 * WebView, ligada ao núcleo em Python (notadireta.ponte) pelo objeto "Nativo".
 *
 * A tela só carrega arquivos do próprio aplicativo; nenhum endereço da
 * internet é aberto no WebView.
 */
public class MainActivity extends Activity {
    private static final String TELA = "file:///android_asset/tela/index.html";
    private static final int PEDIDO_ARQUIVO = 71;
    private static final int LIMITE_ARQUIVO = 2 * 1024 * 1024;

    private WebView tela;
    private View faixaTopo;
    private View faixaBase;
    private PyObject ponte;
    private String pedidoDeArquivo;
    // Uma operação por vez: o núcleo fala com o governo e grava no banco.
    private final ExecutorService fila = Executors.newSingleThreadExecutor();
    // Buscas (cidade, serviço, conferência) não esperam uma emissão terminar.
    private final ExecutorService rapidas = Executors.newFixedThreadPool(2);

    @Override
    protected void onCreate(Bundle estado) {
        super.onCreate(estado);
        montaJanela();
        File dados = new File(getFilesDir(), "dados");
        //noinspection ResultOfMethodCallIgnored
        dados.mkdirs();
        ponte = Python.getInstance().getModule("notadireta.ponte");
        ponte.callAttr("iniciar", dados.getAbsolutePath());
        App.partidaConcluida();   // o Python respondeu: a partida terminou bem
        tela.loadUrl(TELA);
    }

    private void montaJanela() {
        LinearLayout raiz = new LinearLayout(this);
        raiz.setOrientation(LinearLayout.VERTICAL);
        faixaTopo = new View(this);
        faixaTopo.setBackgroundColor(Color.parseColor("#EEF3F8"));
        faixaBase = new View(this);
        faixaBase.setBackgroundColor(Color.parseColor("#EEF3F8"));
        tela = new WebView(this);
        raiz.addView(faixaTopo, new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0));
        raiz.addView(tela, new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f));
        raiz.addView(faixaBase, new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0));
        setContentView(raiz);

        // A janela vai de borda a borda (obrigatório no Android 15): as faixas
        // ocupam o espaço das barras do sistema e do teclado, e a tela fica entre elas.
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            getWindow().setDecorFitsSystemWindows(false);
        }
        raiz.setOnApplyWindowInsetsListener((v, bordas) -> {
            int topo;
            int base;
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                android.graphics.Insets b = bordas.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout() | WindowInsets.Type.ime());
                topo = b.top;
                base = b.bottom;
            } else {
                topo = bordas.getSystemWindowInsetTop();
                base = bordas.getSystemWindowInsetBottom();
            }
            ajustaAltura(faixaTopo, topo);
            ajustaAltura(faixaBase, base);
            return bordas;
        });

        WebSettings ajustes = tela.getSettings();
        ajustes.setJavaScriptEnabled(true);
        ajustes.setDomStorageEnabled(false);
        ajustes.setAllowContentAccess(false);
        ajustes.setAllowFileAccess(false);
        ajustes.setTextZoom(100);
        tela.setOverScrollMode(View.OVER_SCROLL_NEVER);
        tela.setBackgroundColor(Color.parseColor("#EEF3F8"));
        tela.addJavascriptInterface(new Nativo(), "Nativo");
        tela.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest pedido) {
                // Nada além da própria tela é carregado aqui dentro. Endereço https de fora
                // (o portal da Receita, por exemplo) abre no navegador do aparelho.
                String destino = pedido.getUrl().toString();
                if (destino.startsWith("file:///android_asset/tela/")) return false;
                if (destino.startsWith("https://")) {
                    try {
                        startActivity(new Intent(Intent.ACTION_VIEW, pedido.getUrl()));
                    } catch (android.content.ActivityNotFoundException e) {
                        android.widget.Toast.makeText(MainActivity.this, "Não há navegador instalado para abrir o endereço.", android.widget.Toast.LENGTH_LONG).show();
                    }
                }
                return true;
            }
        });
    }

    private static void ajustaAltura(View v, int altura) {
        if (v.getLayoutParams().height != altura) {
            v.getLayoutParams().height = altura;
            v.requestLayout();
        }
    }

    /** Entrega uma resposta à tela: window.__resposta(id, textoJson). */
    private void responde(String id, String json) {
        String chamada = "window.__resposta(" + JSONObject.quote(id) + "," + JSONObject.quote(json) + ")";
        runOnUiThread(() -> tela.evaluateJavascript(chamada, null));
    }

    private static String falha(String texto) {
        try {
            return new JSONObject().put("ok", false).put("erro", texto).toString();
        } catch (Exception e) {
            return "{\"ok\":false,\"erro\":\"erro\"}";
        }
    }

    /** O que a tela pode pedir ao aparelho. Cada método é chamado pelo JavaScript da tela. */
    private final class Nativo {
        @JavascriptInterface
        public void chamar(String id, String metodo, String argumentos) {
            boolean demorada = metodo.equals("emitir") || metodo.equals("resolver") || metodo.equals("cancelar")
                    || metodo.equals("testar_conexao") || metodo.equals("guardar_certificado");
            (demorada ? fila : rapidas).execute(() -> {
                String resposta;
                try {
                    resposta = ponte.callAttr("chamar", metodo, argumentos).toString();
                } catch (Throwable e) {
                    resposta = falha("O aplicativo encontrou um erro inesperado. " + e.getClass().getSimpleName());
                }
                responde(id, resposta);
            });
        }

        @JavascriptInterface
        public void escolherArquivo(String id) {
            runOnUiThread(() -> {
                pedidoDeArquivo = id;
                Intent escolha = new Intent(Intent.ACTION_OPEN_DOCUMENT);
                escolha.addCategory(Intent.CATEGORY_OPENABLE);
                escolha.setType("*/*");
                escolha.putExtra(Intent.EXTRA_MIME_TYPES, new String[]{"application/x-pkcs12", "application/pkcs12", "application/octet-stream"});
                try {
                    startActivityForResult(escolha, PEDIDO_ARQUIVO);
                } catch (Exception e) {
                    pedidoDeArquivo = null;
                    responde(id, falha("Este aparelho não tem um aplicativo para escolher arquivos."));
                }
            });
        }

        @JavascriptInterface
        public void compartilhar(String caminho, String tipo, String nome) {
            runOnUiThread(() -> entrega(caminho, tipo, nome, true));
        }

        @JavascriptInterface
        public void abrir(String caminho, String tipo, String nome) {
            runOnUiThread(() -> entrega(caminho, tipo, nome, false));
        }

        @JavascriptInterface
        public void copiar(String texto) {
            ClipboardManager area = (ClipboardManager) getSystemService(Context.CLIPBOARD_SERVICE);
            area.setPrimaryClip(ClipData.newPlainText("Chave da nota", texto));
        }
    }

    /** Abre ou compartilha um arquivo da pasta de notas, por endereço temporário de leitura. */
    private void entrega(String caminho, String tipo, String nome, boolean compartilhar) {
        try {
            Uri endereco = FileProvider.getUriForFile(this, "com.notadireta.app.arquivos", new File(caminho));
            Intent pedido;
            if (compartilhar) {
                pedido = new Intent(Intent.ACTION_SEND);
                pedido.setType(tipo);
                pedido.putExtra(Intent.EXTRA_STREAM, endereco);
                pedido.putExtra(Intent.EXTRA_SUBJECT, nome);
                pedido.setClipData(ClipData.newRawUri(nome, endereco));
            } else {
                pedido = new Intent(Intent.ACTION_VIEW);
                pedido.setDataAndType(endereco, tipo);
            }
            pedido.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
            try {
                startActivity(compartilhar ? Intent.createChooser(pedido, "Enviar a nota") : pedido);
            } catch (Exception semLeitor) {
                // Sem aplicativo para abrir PDF: oferece enviar para outro lugar.
                if (!compartilhar) {
                    entrega(caminho, tipo, nome, true);
                }
            }
        } catch (Exception e) {
            tela.evaluateJavascript("window.__aviso && window.__aviso(" + JSONObject.quote("Não foi possível abrir o arquivo.") + ")", null);
        }
    }

    @Override
    protected void onActivityResult(int pedido, int resultado, Intent dados) {
        super.onActivityResult(pedido, resultado, dados);
        if (pedido != PEDIDO_ARQUIVO || pedidoDeArquivo == null) {
            return;
        }
        String id = pedidoDeArquivo;
        pedidoDeArquivo = null;
        if (resultado != RESULT_OK || dados == null || dados.getData() == null) {
            responde(id, "{\"ok\":true,\"dado\":null}");
            return;
        }
        Uri endereco = dados.getData();
        rapidas.execute(() -> {
            try (InputStream entrada = getContentResolver().openInputStream(endereco)) {
                ByteArrayOutputStream saida = new ByteArrayOutputStream();
                byte[] bloco = new byte[16384];
                int lidos;
                while ((lidos = entrada.read(bloco)) > 0) {
                    saida.write(bloco, 0, lidos);
                    if (saida.size() > LIMITE_ARQUIVO) {
                        responde(id, falha("Arquivo grande demais para ser um certificado."));
                        return;
                    }
                }
                JSONObject dado = new JSONObject()
                        .put("nome", nomeDoArquivo(endereco))
                        .put("b64", Base64.encodeToString(saida.toByteArray(), Base64.NO_WRAP));
                responde(id, new JSONObject().put("ok", true).put("dado", dado).toString());
            } catch (Exception e) {
                responde(id, falha("Não foi possível ler o arquivo escolhido."));
            }
        });
    }

    private String nomeDoArquivo(Uri endereco) {
        try (Cursor c = getContentResolver().query(endereco, new String[]{OpenableColumns.DISPLAY_NAME}, null, null, null)) {
            if (c != null && c.moveToFirst()) {
                return c.getString(0);
            }
        } catch (Exception ignorado) {
            // sem nome: usa o genérico
        }
        return "certificado";
    }

    @Override
    public void onBackPressed() {
        // A tela decide: fecha a folha aberta ou volta à primeira aba; se não há o que voltar, o aplicativo vai para o fundo.
        tela.evaluateJavascript("window.voltar ? window.voltar() : false", tratou -> {
            if (!"true".equals(tratou)) {
                moveTaskToBack(true);
            }
        });
    }

    @Override
    protected void onDestroy() {
        fila.shutdown();
        rapidas.shutdown();
        super.onDestroy();
    }
}
