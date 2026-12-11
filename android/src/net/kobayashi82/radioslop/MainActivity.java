package net.kobayashi82.radioslop;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.content.res.ColorStateList;
import android.graphics.Color;
import android.net.ConnectivityManager;
import android.net.Network;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.PowerManager;
import android.provider.Settings;
import android.text.InputType;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.webkit.CookieManager;
import android.webkit.JavascriptInterface;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.TextView;

/** La web de la radio; el sonido lo pone el servicio. Si Authelia pide entrar, se entra aquí mismo. */
public class MainActivity extends Activity {
    private final Handler hilo = new Handler(Looper.getMainLooper());
    private Red red;
    private WebView web;
    private ConnectivityManager.NetworkCallback cambios;
    private String base = "";
    private boolean arrancado, visible, pedida;
    private View marco; // la web mientras se pregunta la dirección: Cancel (o atrás) vuelve a ella tal cual

    @Override
    protected void onCreate(Bundle b) {
        super.onCreate(b);
        red = new Red(this);
        // Bluetooth: para saber que se ha vuelto al coche y seguir sonando.
        java.util.List<String> faltan = new java.util.ArrayList<>();
        if (Build.VERSION.SDK_INT >= 33) faltan.add(Manifest.permission.POST_NOTIFICATIONS);
        if (Build.VERSION.SDK_INT >= 31) faltan.add(Manifest.permission.BLUETOOTH_CONNECT);
        faltan.removeIf(x -> checkSelfPermission(x) == PackageManager.PERMISSION_GRANTED);
        if (!faltan.isEmpty()) requestPermissions(faltan.toArray(new String[0]), 1);
        cambios = new ConnectivityManager.NetworkCallback() {
            @Override public void onAvailable(Network n) { hilo.postDelayed(() -> { if (visible && web != null) ir(false); }, 1500); }
        };
        getSystemService(ConnectivityManager.class).registerDefaultNetworkCallback(cambios);
        if (red.publica().isEmpty()) pregunta(); else muestra();
    }

    @Override
    protected void onStart() {
        super.onStart();
        visible = true;
        if (web != null) {
            web.onResume();
            ir(RadioService.estado.equals("entrar"));
        }
    }

    @Override
    protected void onStop() {
        visible = false;
        if (web != null) web.onPause();
        CookieManager.getInstance().flush();
        super.onStop();
    }

    @Override
    protected void onDestroy() {
        getSystemService(ConnectivityManager.class).unregisterNetworkCallback(cambios);
        hilo.removeCallbacksAndMessages(null);
        if (web != null) web.destroy();
        super.onDestroy();
    }

    @Override
    public void onBackPressed() {
        if (marco != null) { vuelve(); return; }
        if (web != null && web.canGoBack() && !suya(web.getUrl(), "/")) web.goBack(); else moveTaskToBack(true);
    }

    private boolean suya(String url, String ruta) {
        return url != null && url.equals(base + ruta);
    }

    // -- Dirección
    private void pregunta() {
        float d = getResources().getDisplayMetrics().density;
        LinearLayout caja = new LinearLayout(this);
        caja.setOrientation(LinearLayout.VERTICAL);
        caja.setGravity(Gravity.CENTER_VERTICAL);
        int p = (int) (28 * d);
        caja.setPadding(p, p, p, p);
        caja.setBackgroundColor(0xff16130f);
        TextView t = new TextView(this);
        t.setText("Radio Slop");
        t.setTextColor(0xfff5ecdf);
        t.setTextSize(34);
        t.setTypeface(null, android.graphics.Typeface.BOLD);
        TextView s = new TextView(this);
        s.setText("Station address");
        s.setTextColor(0xffb3a491);
        s.setPadding(0, p / 2, 0, 0);
        EditText e = new EditText(this);
        e.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        e.setSingleLine();
        e.setHint("radio.example.net");
        e.setHintTextColor(0xff6d6255);
        e.setTextColor(0xfff5ecdf);
        e.setBackgroundTintList(ColorStateList.valueOf(0xffff6a3d));
        e.setText(red.publica());
        Button b = new Button(this);
        b.setText("Connect");
        b.setTextColor(0xff16130f);
        b.setBackgroundTintList(ColorStateList.valueOf(0xffff6a3d));
        b.setOnClickListener(v -> {
            String u = Red.limpia(e.getText().toString());
            if (u.isEmpty()) { e.setError("That does not look like a valid address. Outside your home network it must be https."); return; }
            if (!u.equals(red.publica())) red.publica(u);
            RadioService.base = "";
            arrancado = false;
            marco = null;
            if (web != null) { web.destroy(); web = null; base = ""; }
            muestra();
        });
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        lp.topMargin = p / 2;
        caja.addView(t);
        caja.addView(s);
        caja.addView(e);
        caja.addView(b, lp);
        // Desde los ajustes: la web sigue ahí debajo, y se puede volver sin cambiar nada.
        if (web != null) {
            Button c = new Button(this);
            c.setText("Cancel");
            c.setTextColor(0xfff5ecdf);
            c.setBackgroundTintList(ColorStateList.valueOf(0xff2a241d));
            c.setOnClickListener(v -> vuelve());
            LinearLayout.LayoutParams lc = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
            lc.topMargin = p / 4;
            caja.addView(c, lc);
            marco = (View) web.getParent();
        }
        setContentView(caja);
    }

    private void vuelve() {
        View m = marco;
        marco = null;
        if (m != null) setContentView(m);
    }

    // -- Web
    private void muestra() {
        web = new WebView(this);
        web.setBackgroundColor(0xff16130f);
        WebSettings a = web.getSettings();
        a.setJavaScriptEnabled(true);
        a.setDomStorageEnabled(true);
        a.setAllowFileAccess(false);
        a.setAllowContentAccess(false);
        a.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        a.setUserAgentString(a.getUserAgentString() + " RadioSlopApp");
        CookieManager.getInstance().setAcceptCookie(true);
        web.addJavascriptInterface(new Puente(), "RadioApp");
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) {
                Uri u = r.getUrl();
                if (nuestra(u)) return false;
                try { startActivity(new Intent(Intent.ACTION_VIEW, u)); } catch (Exception ignored) { }
                return true;
            }

            @Override
            public void onPageFinished(WebView v, String url) {
                if (!suya(url, "/")) return;
                v.clearHistory();
                CookieManager.getInstance().flush();
                final String b = base;
                new Thread(() -> {
                    if (!red.esDeCasa(b)) red.aprende();
                    Version.mira(MainActivity.this, red, b);
                }).start();
                if (!arrancado || RadioService.estado.equals("entrar")) {
                    arrancado = true;
                    RadioService.orden(MainActivity.this, RadioService.SUENA);
                    bateria();
                }
            }

            @Override
            public void onReceivedError(WebView v, WebResourceRequest r, WebResourceError e) {
                if (!r.isForMainFrame()) return;
                v.loadData("<meta name=viewport content='width=device-width'><body style='background:#16130f;color:#b3a491;font:16px sans-serif;padding:32px'>"
                        + "<h2 style='color:#f5ecdf'>Can't reach the station</h2>It may be off, or there is no connection. It will try again by itself.", "text/html; charset=utf-8", null);
                hilo.postDelayed(() -> { if (visible && web == v) ir(true); }, 5000);
            }
        });
        LinearLayout caja = new LinearLayout(this);
        caja.setBackgroundColor(0xff16130f);
        caja.setFitsSystemWindows(true);
        caja.addView(web, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
        setContentView(caja);
        ir(true);
    }

    /** La propia radio y la página de acceso, que comparte dominio con ella. */
    private boolean nuestra(Uri u) {
        String h = u.getHost(), m = Uri.parse(base).getHost();
        if (h == null || m == null) return false;
        if (h.equals(m)) return true;
        if (!"https".equals(u.getScheme()) || !base.startsWith("https://")) return false;
        int i = m.indexOf('.');
        return i > 0 && m.indexOf('.', i + 1) > 0 && (h.endsWith(m.substring(i)) || h.equals(m.substring(i + 1)));
    }

    /** Elige camino y, si ha cambiado o se fuerza, carga la web por él. */
    private void ir(boolean fuerza) {
        if (pedida) return;
        pedida = true;
        new Thread(() -> {
            String b = red.elegir();
            hilo.post(() -> {
                pedida = false;
                if (web == null || b.isEmpty()) return;
                if (!fuerza && b.equals(base)) return;
                base = b;
                web.loadUrl(b + "/");
            });
        }).start();
    }

    /** Sin esto, algunos móviles cortan el sonido al rato de apagar la pantalla. Se pide una vez. */
    private void bateria() {
        PowerManager pm = getSystemService(PowerManager.class);
        if (pm.isIgnoringBatteryOptimizations(getPackageName())) return;
        if (getPreferences(Context.MODE_PRIVATE).getBoolean("bateria", false)) return;
        getPreferences(Context.MODE_PRIVATE).edit().putBoolean("bateria", true).apply();
        new AlertDialog.Builder(this).setTitle("With the screen off")
                .setMessage("To keep the radio playing, let it run without battery restrictions.")
                .setPositiveButton("Allow", (d, w) -> {
                    try {
                        startActivity(new Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, Uri.parse("package:" + getPackageName())));
                    } catch (Exception ignored) { }
                }).setNegativeButton("Not now", null).show();
    }

    /** Lo que la web puede pedirle a la app. */
    private final class Puente {
        @JavascriptInterface public void alternar() { RadioService.orden(getApplicationContext(), RadioService.ALTERNA); }
        @JavascriptInterface public void idioma(String l) { RadioService.idioma(getApplicationContext(), l); }
        @JavascriptInterface public String estado() { return RadioService.estado; }
        @JavascriptInterface public double instante() { return RadioService.instante(); }
        @JavascriptInterface public String bandas() { return RadioService.bandas(); }
        @JavascriptInterface public void direccion() { hilo.post(MainActivity.this::pregunta); }
        @JavascriptInterface public void saltar() { RadioService.saltar(); }
    }
}
