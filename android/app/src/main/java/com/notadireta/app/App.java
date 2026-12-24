package com.notadireta.app;

import android.content.Context;
import android.system.Os;
import android.util.Log;

import com.chaquo.python.android.PyApplication;

import java.io.File;
import java.io.FileOutputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;

/**
 * Cuida da partida do aplicativo: guarda as mensagens de erro e conserta a
 * instalação do Python quando a partida anterior não terminou.
 *
 * O Python do aplicativo é extraído para o armazenamento na primeira abertura
 * depois de instalar ou atualizar. Se o aparelho desliga logo depois (bateria,
 * travamento), os arquivos extraídos podem se perder enquanto o registro de
 * "já extraído" fica. A partir daí o Python não acha as próprias bibliotecas,
 * encerra o processo e o aplicativo fecha ao abrir, sempre, sem mensagem. Foi
 * visto no emulador em 24/12/2026 (desligado segundos após a primeira abertura).
 *
 * A defesa: uma marca é gravada antes de o Python iniciar e apagada quando o
 * programa responde. Se a marca ainda existe na partida seguinte, os arquivos
 * do Python são apagados e extraídos de novo. Os dados do usuário (pasta
 * "dados": notas, clientes, certificado) não são tocados.
 */
public class App extends PyApplication {
    private static final String TAG = "NotaDireta";
    private static File marca;

    @Override
    protected void attachBaseContext(Context base) {
        super.attachBaseContext(base);
        try {
            guardaMensagens(base);
            marca = new File(base.getFilesDir(), "partida-em-andamento");
            File python = new File(base.getFilesDir(), "chaquopy");
            if (marca.exists()) {
                Log.w(TAG, "A partida anterior não terminou: os arquivos do Python serão extraídos de novo.");
                apagaPython(base);
            } else if (temArquivoVazio(python, 0)) {
                // Sinal típico de desligamento logo após a extração: o arquivo existe, mas sem conteúdo.
                Log.w(TAG, "Arquivo do Python vazio: os arquivos serão extraídos de novo.");
                apagaPython(base);
            }
            try (FileOutputStream f = new FileOutputStream(marca)) {
                f.write(1);
                f.getFD().sync();
            }
        } catch (Exception e) {
            Log.w(TAG, "Preparação da partida: " + e);
        }
    }

    /** Chamado quando o programa em Python respondeu: a partida terminou bem. */
    public static void partidaConcluida() {
        if (marca != null && !marca.delete() && marca.exists()) {
            Log.w(TAG, "Não foi possível apagar a marca de partida.");
        }
    }

    /** Desvia a saída de erros nativa para um arquivo e registra o que a partida anterior deixou. */
    private static void guardaMensagens(Context base) throws Exception {
        File atual = new File(base.getCacheDir(), "partida.txt");
        if (atual.length() > 0) {
            Log.i(TAG, "Mensagens da partida anterior: " + new String(Files.readAllBytes(atual.toPath()), StandardCharsets.UTF_8));
        }
        try (FileOutputStream saida = new FileOutputStream(atual, false)) {
            Os.dup2(saida.getFD(), 2);   // 2 = saída de erros nativa, onde o Python escreve quando não consegue iniciar
        }
    }

    /** Apaga o que o Chaquopy extraiu e o registro do que ele acha que extraiu. */
    private static void apagaPython(Context base) {
        apaga(new File(base.getFilesDir(), "chaquopy"));
        File[] registros = new File(base.getApplicationInfo().dataDir, "shared_prefs").listFiles();
        if (registros == null) return;
        for (File r : registros) {
            String nome = r.getName();
            if (nome.startsWith("chaquopy") && nome.endsWith(".xml")) {
                base.deleteSharedPreferences(nome.substring(0, nome.length() - 4));
            }
        }
    }

    /** Bibliotecas de partida do Python (arquivos .imy e módulos nativos) nunca são vazias. */
    private static boolean temArquivoVazio(File pasta, int nivel) {
        File[] filhos = pasta.listFiles();
        if (filhos == null) return false;
        for (File f : filhos) {
            if (f.isDirectory()) {
                if ((nivel == 0 && f.getName().equals("bootstrap-native")) || nivel > 0) {
                    if (temArquivoVazio(f, nivel + 1)) return true;
                }
            } else if (f.length() == 0 && (nivel > 0 || f.getName().endsWith(".imy"))) {
                return true;
            }
        }
        return false;
    }

    private static void apaga(File alvo) {
        File[] filhos = alvo.listFiles();
        if (filhos != null) {
            for (File f : filhos) apaga(f);
        }
        alvo.delete();
    }
}
