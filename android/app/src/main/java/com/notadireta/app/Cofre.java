package com.notadireta.app;

import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Base64;

import java.security.KeyStore;

import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;

/**
 * Protege o certificado digital e a senha guardados no aparelho.
 *
 * A chave (AES-256, modo GCM) nasce e fica dentro do Android Keystore: não
 * pode ser lida nem copiada, nem por este aplicativo. Os arquivos gravados
 * só abrem neste aparelho e nesta instalação.
 *
 * Chamado pelo núcleo em Python (notadireta/ponte.py), com os dados em base64.
 */
public final class Cofre {
    private static final String APELIDO = "notadireta_certificado";
    private static final int TAM_IV = 12;

    private Cofre() {
    }

    private static SecretKey chave() throws Exception {
        KeyStore cofre = KeyStore.getInstance("AndroidKeyStore");
        cofre.load(null);
        if (cofre.containsAlias(APELIDO)) {
            return ((KeyStore.SecretKeyEntry) cofre.getEntry(APELIDO, null)).getSecretKey();
        }
        KeyGenerator gerador = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore");
        gerador.init(new KeyGenParameterSpec.Builder(APELIDO, KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256)
                .build());
        return gerador.generateKey();
    }

    /** Recebe e devolve base64. O resultado é o vetor inicial (12 bytes) seguido do texto cifrado. */
    public static String proteger(String dadosB64) throws Exception {
        Cipher cifra = Cipher.getInstance("AES/GCM/NoPadding");
        cifra.init(Cipher.ENCRYPT_MODE, chave());
        byte[] iv = cifra.getIV();
        byte[] cifrado = cifra.doFinal(Base64.decode(dadosB64, Base64.NO_WRAP));
        byte[] saida = new byte[iv.length + cifrado.length];
        System.arraycopy(iv, 0, saida, 0, iv.length);
        System.arraycopy(cifrado, 0, saida, iv.length, cifrado.length);
        return Base64.encodeToString(saida, Base64.NO_WRAP);
    }

    public static String desproteger(String dadosB64) throws Exception {
        byte[] entrada = Base64.decode(dadosB64, Base64.NO_WRAP);
        if (entrada.length <= TAM_IV) {
            throw new IllegalArgumentException("dado guardado incompleto");
        }
        Cipher cifra = Cipher.getInstance("AES/GCM/NoPadding");
        cifra.init(Cipher.DECRYPT_MODE, chave(), new GCMParameterSpec(128, entrada, 0, TAM_IV));
        byte[] claro = cifra.doFinal(entrada, TAM_IV, entrada.length - TAM_IV);
        return Base64.encodeToString(claro, Base64.NO_WRAP);
    }
}
