package net.kobayashi82.radioslop;

import android.app.Activity;
import android.app.AlertDialog;
import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.PackageInstaller;
import android.net.Uri;
import android.os.Build;
import android.provider.Settings;
import android.widget.Toast;

import org.json.JSONObject;

import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;

/** Si la radio tiene una app más nueva, la ofrece. Android solo la instala si lleva la misma firma que esta. */
final class Version {
    private static final String HECHO = "net.kobayashi82.radioslop.INSTALADA";
    private static long mirado;
    private static int dicho;

    static void mira(Activity a, Red red, String base) {
        long ahora = System.currentTimeMillis();
        if (ahora - mirado < 30 * 60_000) return;
        try {
            JSONObject v = new JSONObject(red.pide(base, "/api/app"));
            mirado = ahora;
            int nuevo = v.getInt("codigo");
            if (nuevo <= a.getPackageManager().getPackageInfo(a.getPackageName(), 0).versionCode || nuevo == dicho) return;
            dicho = nuevo;
            a.runOnUiThread(() -> {
                if (a.isFinishing()) return;
                new AlertDialog.Builder(a).setTitle("Hay una versión nueva").setMessage("Radio Slop " + v.optString("version"))
                        .setPositiveButton("Actualizar", (d, w) -> empieza(a, red, base)).setNegativeButton("Luego", null).show();
            });
        } catch (Exception ignored) { }
    }

    private static void empieza(Activity a, Red red, String base) {
        if (Build.VERSION.SDK_INT >= 26 && !a.getPackageManager().canRequestPackageInstalls()) {
            dicho = 0;
            mirado = 0;
            Toast.makeText(a, "Permite instalar desde Radio Slop y vuelve.", Toast.LENGTH_LONG).show();
            a.startActivity(new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:" + a.getPackageName())));
            return;
        }
        Toast.makeText(a, "Descargando…", Toast.LENGTH_SHORT).show();
        Context c = a.getApplicationContext();
        new Thread(() -> {
            try {
                instala(a, c, red, base);
            } catch (Exception e) {
                dicho = 0;
                a.runOnUiThread(() -> Toast.makeText(c, "No se ha podido actualizar.", Toast.LENGTH_LONG).show());
            }
        }).start();
    }

    private static void instala(Activity a, Context c, Red red, String base) throws Exception {
        PackageInstaller pi = c.getPackageManager().getPackageInstaller();
        PackageInstaller.SessionParams p = new PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL);
        p.setAppPackageName(c.getPackageName());
        int id = pi.createSession(p);
        HttpURLConnection h = red.abre(base, "/app.apk", 20000);
        try (PackageInstaller.Session s = pi.openSession(id)) {
            try (InputStream e = h.getInputStream(); OutputStream o = s.openWrite("app", 0, -1)) {
                byte[] b = new byte[16384];
                for (int n; (n = e.read(b)) > 0; ) o.write(b, 0, n);
                s.fsync(o);
            }
            BroadcastReceiver r = new BroadcastReceiver() {
                @Override public void onReceive(Context x, Intent i) {
                    int n = i.getIntExtra(PackageInstaller.EXTRA_STATUS, -99);
                    if (n == PackageInstaller.STATUS_PENDING_USER_ACTION) {
                        Intent pide = i.getParcelableExtra(Intent.EXTRA_INTENT);
                        if (pide != null) a.startActivity(pide);
                        return;
                    }
                    c.unregisterReceiver(this);
                    if (n != PackageInstaller.STATUS_SUCCESS) dicho = 0;
                }
            };
            IntentFilter f = new IntentFilter(HECHO);
            if (Build.VERSION.SDK_INT >= 33) c.registerReceiver(r, f, Context.RECEIVER_NOT_EXPORTED); else c.registerReceiver(r, f);
            // Con el paquete puesto, solo lo recibe esta app; tiene que poder rellenarlo el instalador.
            PendingIntent t = PendingIntent.getBroadcast(c, id, new Intent(HECHO).setPackage(c.getPackageName()),
                    PendingIntent.FLAG_UPDATE_CURRENT | (Build.VERSION.SDK_INT >= 31 ? PendingIntent.FLAG_MUTABLE : 0));
            s.commit(t.getIntentSender());
        } finally {
            h.disconnect();
        }
    }
}
