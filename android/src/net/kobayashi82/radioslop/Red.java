package net.kobayashi82.radioslop;

import android.content.Context;
import android.content.SharedPreferences;
import android.net.Uri;
import android.webkit.CookieManager;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.util.List;
import java.util.Map;

import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;

/** Por dónde se llega a la radio: la red de casa, si de verdad está ahí, o la dirección pública. */
final class Red {
    /** Authelia pide entrar de nuevo. */
    static final class HayQueEntrar extends IOException { }

    private final SharedPreferences datos;

    Red(Context c) {
        datos = c.getSharedPreferences("radio", Context.MODE_PRIVATE);
    }

    String publica() {
        return datos.getString("publica", "");
    }

    void publica(String url) {
        datos.edit().clear().putString("publica", url).apply();
    }

    /** Lo que escribe la persona, a dirección completa. Fuera de la red local se obliga a https. */
    static String limpia(String t) {
        t = t.trim().replaceAll("/+$", "");
        if (t.isEmpty()) return "";
        if (!t.contains("://")) t = (local(t) ? "http://" : "https://") + t;
        Uri u = Uri.parse(t);
        String h = u.getHost();
        if (h == null || h.isEmpty()) return "";
        boolean http = "http".equals(u.getScheme()), https = "https".equals(u.getScheme());
        if (!https && !(http && local(h))) return "";
        return u.getScheme() + "://" + u.getEncodedAuthority();
    }

    private static boolean local(String h) {
        h = h.replaceAll("[:/].*", "");
        return h.matches("(10|127)\\..*|192\\.168\\..*|172\\.(1[6-9]|2\\d|3[01])\\..*") || h.equals("localhost") || h.endsWith(".local");
    }

    boolean esDeCasa(String base) {
        return !base.equals(publica());
    }

    /** La de casa, si contesta y demuestra que es la nuestra; si no, la pública. Tarda como mucho un segundo y pico. */
    String elegir() {
        String clave = datos.getString("clave", "");
        if (!clave.isEmpty()) {
            try {
                JSONArray casas = new JSONArray(datos.getString("casa", "[]"));
                for (int i = 0; i < casas.length(); i++) {
                    String base = limpia(casas.getString(i));
                    if (!base.isEmpty() && esLaNuestra(base, clave)) return base;
                }
            } catch (Exception ignored) { }
        }
        return publica();
    }

    private boolean esLaNuestra(String base, String clave) {
        try {
            byte[] azar = new byte[16];
            new SecureRandom().nextBytes(azar);
            String reto = hex(azar);
            HttpURLConnection c = (HttpURLConnection) new URL(base + "/api/radio?reto=" + reto).openConnection();
            c.setConnectTimeout(1200);
            c.setReadTimeout(1500);
            c.setInstanceFollowRedirects(false);
            try {
                if (c.getResponseCode() != 200) return false;
                Mac mac = Mac.getInstance("HmacSHA256");
                mac.init(new SecretKeySpec(clave.getBytes("US-ASCII"), "HmacSHA256"));
                String espero = hex(mac.doFinal(reto.getBytes("US-ASCII")));
                return MessageDigest.isEqual(espero.getBytes(), new JSONObject(texto(c.getInputStream())).optString("prueba").getBytes());
            } finally {
                c.disconnect();
            }
        } catch (Exception e) {
            return false;
        }
    }

    /** Pregunta a la pública dónde está en casa y con qué clave se reconoce. Solo por https. */
    void aprende() {
        if (!publica().startsWith("https://")) return;
        try {
            JSONObject r = new JSONObject(pide(publica(), "/api/radio"));
            if (r.has("clave"))
                datos.edit().putString("clave", r.getString("clave")).putString("casa", r.optJSONArray("casa") == null ? "[]" : r.getJSONArray("casa").toString()).apply();
        } catch (Exception ignored) { }
    }

    String pide(String base, String ruta) throws IOException {
        HttpURLConnection c = abre(base, ruta, 8000);
        try {
            return texto(c.getInputStream());
        } finally {
            c.disconnect();
        }
    }

    /** Conexión ya aceptada. La cookie de acceso solo viaja a la pública y cifrada. */
    HttpURLConnection abre(String base, String ruta, int espera) throws IOException {
        HttpURLConnection c = (HttpURLConnection) new URL(base + ruta).openConnection();
        c.setConnectTimeout(8000);
        c.setReadTimeout(espera);
        c.setInstanceFollowRedirects(false);
        c.setUseCaches(false);
        if (base.startsWith("https://")) {
            String galleta = CookieManager.getInstance().getCookie(base);
            if (galleta != null) c.setRequestProperty("Cookie", galleta);
        }
        int n = c.getResponseCode();
        if (base.startsWith("https://")) {
            for (Map.Entry<String, List<String>> e : c.getHeaderFields().entrySet())
                if (e.getKey() != null && e.getKey().equalsIgnoreCase("Set-Cookie"))
                    for (String v : e.getValue()) CookieManager.getInstance().setCookie(base, v);
        }
        if (n == 200) return c;
        c.disconnect();
        if (n == 401 || n == 403 || n / 100 == 3) throw new HayQueEntrar();
        throw new IOException("respuesta " + n);
    }

    static String texto(InputStream e) throws IOException {
        ByteArrayOutputStream s = new ByteArrayOutputStream();
        byte[] b = new byte[8192];
        for (int n; (n = e.read(b)) > 0 && s.size() < 2_000_000; ) s.write(b, 0, n);
        return s.toString("UTF-8");
    }

    static String hex(byte[] b) {
        StringBuilder s = new StringBuilder();
        for (byte x : b) s.append(String.format("%02x", x));
        return s.toString();
    }
}
