package net.kobayashi82.radioslop;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.ServiceInfo;
import android.graphics.BitmapFactory;
import android.media.AudioAttributes;
import android.media.AudioFocusRequest;
import android.media.AudioManager;
import android.media.MediaMetadata;
import android.media.session.MediaSession;
import android.media.session.PlaybackState;
import android.net.ConnectivityManager;
import android.net.Network;
import android.net.wifi.WifiManager;
import android.os.Build;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.PowerManager;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.IOException;
import java.net.HttpURLConnection;
import java.util.Locale;
import java.util.UUID;

/** Suena en segundo plano: notificación, pantalla de bloqueo, auriculares, llamadas y cambios de red. */
public class RadioService extends Service {
    static final String SUENA = "suena", PARA = "para", ALTERNA = "alterna", VUELVE = "vuelve", RED = "red";
    private static final int AVISO = 1, ENTRAR = 2;

    /** Lo que ve la pantalla. */
    static volatile String estado = "parada";
    static volatile String base = "";
    private static volatile Reproductor actual;
    private static volatile String idioma;

    /** Qué emisora se oye: la que se eligió en la web. */
    static String idioma(Context c) {
        if (idioma == null) idioma = c.getSharedPreferences("emisora", MODE_PRIVATE).getString("idioma", "mix");
        return idioma;
    }

    static void idioma(Context c, String l) {
        if (l == null || !l.matches("[a-z]{2,3}") || l.equals(idioma(c))) return;
        idioma = l;
        c.getSharedPreferences("emisora", MODE_PRIVATE).edit().putString("idioma", l).apply();
        Reproductor r = actual;
        if (quiero && r != null) r.para(); // el bucle vuelve a conectar, ya con la otra
    }

    private final Handler hilo = new Handler(Looper.getMainLooper());
    private Red red;
    private MediaSession sesion;
    private AudioManager audio;
    private AudioFocusRequest foco;
    private PowerManager.WakeLock despierto;
    private WifiManager.WifiLock wifi;
    private ConnectivityManager.NetworkCallback cambios;
    private static volatile boolean quiero;
    private static volatile boolean saltando; // volviendo a entrar tras saltar: se sigue viendo como sonando
    private boolean porLlamada;
    private volatile Thread bucle;
    private volatile String titulo = "Radio Slop";
    private volatile boolean eligeOtra = true; // casa o pública: se vuelve a mirar al cambiar de red o si falla

    /** Instante de la emisión que se oye, o -1. */
    static double instante() {
        Reproductor r = actual;
        return r == null ? -1 : r.instante();
    }

    /** La radio ha pasado a lo siguiente: se vuelve a entrar, sin lo que quedaba en el colchón, para oírlo ya. */
    static void saltar() {
        Reproductor r = actual;
        if (!quiero || r == null) return;
        saltando = true; // no es un corte: ni «reconectando» ni espera
        r.para(); // el bucle vuelve a conectar
    }

    static boolean quiere() {
        return quiero;
    }

    static String bandas() {
        Reproductor r = actual;
        return r == null || !estado.equals("sonando") ? "" : r.bandas();
    }

    static void orden(Context c, String que) {
        Intent i = new Intent(c, RadioService.class).setAction(que);
        if (Build.VERSION.SDK_INT >= 26) c.startForegroundService(i); else c.startService(i);
    }

    @Override
    public void onCreate() {
        red = new Red(this);
        audio = getSystemService(AudioManager.class);
        despierto = getSystemService(PowerManager.class).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "radioslop:suena");
        wifi = ((WifiManager) getApplicationContext().getSystemService(WIFI_SERVICE)).createWifiLock(WifiManager.WIFI_MODE_FULL_HIGH_PERF, "radioslop:wifi");
        NotificationManager nm = getSystemService(NotificationManager.class);
        if (Build.VERSION.SDK_INT >= 26) {
            nm.createNotificationChannel(new NotificationChannel("suena", "Now playing", NotificationManager.IMPORTANCE_LOW));
            nm.createNotificationChannel(new NotificationChannel("entrar", "Sign in again", NotificationManager.IMPORTANCE_DEFAULT));
        }
        sesion = new MediaSession(this, "RadioSlop");
        sesion.setCallback(new MediaSession.Callback() {
            @Override public void onPlay() { empezar(); }
            @Override public void onPause() { if (quiero) Vuelta.cortada(RadioService.this); parar(); }
            @Override public void onStop() { if (quiero) Vuelta.cortada(RadioService.this); parar(); }
        });
        // Con la app cerrada, el botón del coche llega a Vuelta.
        sesion.setMediaButtonReceiver(PendingIntent.getBroadcast(this, 0, new Intent(Intent.ACTION_MEDIA_BUTTON).setClass(this, Vuelta.class),
                Build.VERSION.SDK_INT >= 31 ? PendingIntent.FLAG_MUTABLE : 0));
        sesion.setActive(true);
        registerReceiver(auriculares, new IntentFilter(AudioManager.ACTION_AUDIO_BECOMING_NOISY));
        cambios = new ConnectivityManager.NetworkCallback() {
            private Network ultima;
            @Override public void onAvailable(Network n) {
                // Ha cambiado de red: si se podía ir por otro camino, se va.
                if (ultima != null && !n.equals(ultima)) hilo.postDelayed(RadioService.this::otroCamino, 1500);
                else { Reproductor r = actual; if (r != null) r.despierta(); } // vuelve la red: a reintentar ya
                ultima = n;
            }
        };
        getSystemService(ConnectivityManager.class).registerDefaultNetworkCallback(cambios);
    }

    private final BroadcastReceiver auriculares = new BroadcastReceiver() {
        @Override public void onReceive(Context c, Intent i) {
            if (quiero) Vuelta.cortada(RadioService.this);
            parar();
        }
    };

    @Override
    public int onStartCommand(Intent i, int f, int id) {
        String que = i == null || i.getAction() == null ? "" : i.getAction();
        primerPlano();
        if (que.equals(SUENA)) empezar();
        else if (que.equals(PARA)) { Vuelta.olvida(this); parar(); }
        else if (que.equals(ALTERNA)) { if (quiero) { Vuelta.olvida(this); parar(); } else empezar(); }
        else if (que.equals(VUELVE)) hilo.postDelayed(this::empezar, 2000); // a que el sonido salga ya por el coche
        else if (!quiero) parar();
        return START_NOT_STICKY;
    }

    private void otroCamino() {
        eligeOtra = true;
        Reproductor r = actual;
        if (quiero && r != null) r.reconecta(); // sigue por la red nueva donde lo dejó
    }

    private synchronized void empezar() {
        porLlamada = false;
        Vuelta.olvida(this);
        if (quiero) return;
        if (Build.VERSION.SDK_INT >= 26) {
            foco = new AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN)
                    .setAudioAttributes(new AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA).setContentType(AudioAttributes.CONTENT_TYPE_MUSIC).build())
                    .setOnAudioFocusChangeListener(this::foco, hilo).build();
            audio.requestAudioFocus(foco);
        } else audio.requestAudioFocus(this::foco, AudioManager.STREAM_MUSIC, AudioManager.AUDIOFOCUS_GAIN);
        quiero = true;
        if (!despierto.isHeld()) despierto.acquire();
        if (!wifi.isHeld()) wifi.acquire();
        getSystemService(NotificationManager.class).cancel(ENTRAR);
        primerPlano();
        Thread t = new Thread(this::bucle, "radio");
        bucle = t;
        t.start();
        Thread m = new Thread(() -> mira(t), "titulos");
        m.start();
    }

    private void foco(int c) {
        Reproductor r = actual;
        if (c == AudioManager.AUDIOFOCUS_LOSS) parar();
        else if (c == AudioManager.AUDIOFOCUS_LOSS_TRANSIENT) {
            if (quiero) { suelta(); porLlamada = true; pinta("parada"); }
        } else if (c == AudioManager.AUDIOFOCUS_LOSS_TRANSIENT_CAN_DUCK) { if (r != null) r.volumen(0.25f); }
        else if (c == AudioManager.AUDIOFOCUS_GAIN) {
            if (r != null) r.volumen(1);
            if (porLlamada) empezar();
        }
    }

    private void suelta() {
        quiero = false;
        saltando = false;
        Reproductor r = actual;
        if (r != null) r.para();
        Thread t = bucle;
        bucle = null;
        if (t != null) t.interrupt();
        if (despierto.isHeld()) despierto.release();
        if (wifi.isHeld()) wifi.release();
    }

    private synchronized void parar() {
        porLlamada = false;
        suelta();
        if (Build.VERSION.SDK_INT >= 26) { if (foco != null) audio.abandonAudioFocusRequest(foco); }
        else audio.abandonAudioFocus(null);
        pinta("parada");
        stopForeground(false); // la notificación queda, para volver a darle, pero ya se puede quitar
        hilo.removeCallbacks(apaga);
        hilo.postDelayed(apaga, 10 * 60_000);
    }

    private final Runnable apaga = () -> { if (!quiero && !porLlamada) stopSelf(); };

    // -- El directo, con reconexión
    private void bucle() {
        Thread yo = Thread.currentThread();
        int fallos = 0;
        while (quiero && bucle == yo) {
            try {
                pinta(fallos == 0 ? "conectando" : "cortada");
                final String l = idioma(this);
                eligeOtra = true;
                Reproductor r = new Reproductor(desde -> conecta(l, desde));
                actual = r;
                if (!quiero || bucle != yo) { r.para(); break; }
                r.suena(new Reproductor.Aviso() {
                    @Override public void empieza() {
                        saltando = false;
                        pinta("sonando");
                        new Thread(() -> reloj(r, l)).start();
                    }
                    @Override public void corte() { pinta("cortada"); }
                    @Override public void vuelve() { pinta("sonando"); }
                });
                fallos = 0;
            } catch (Red.HayQueEntrar e) {
                if (quiero && bucle == yo) {
                    hilo.post(this::pideEntrar);
                    break;
                }
            } catch (IOException e) {
                saltando = false; // si falla de verdad, que se vea
                fallos++;
            }
            if (!quiero || bucle != yo) break;
            pinta("cortada");
            try {
                Thread.sleep(saltando ? 50 : Math.min(20_000, 800L * (1 + fallos)));
            } catch (InterruptedException e) {
                break;
            }
        }
        if (bucle == yo || bucle == null) actual = null;
    }

    /** Abre el directo; tras un corte, pide seguir desde el instante en que se quedó. */
    private HttpURLConnection conecta(String l, double desde) throws IOException {
        String b = base;
        if (eligeOtra || b.isEmpty()) {
            b = red.elegir();
            base = b;
            eligeOtra = false;
        }
        String cliente = "app" + UUID.randomUUID().toString().replace("-", "").substring(0, 20);
        String ruta = "/stream.opus?c=" + cliente + "&l=" + l + "&abs=1" + (desde > 0 ? String.format(Locale.ROOT, "&desde=%.3f", desde) : "");
        try {
            // El directo trae algo cada 200 ms: 6 s callado es que la conexión ha muerto.
            return red.abre(b, ruta, 6000);
        } catch (Red.HayQueEntrar e) {
            throw e;
        } catch (IOException e) {
            eligeOtra = true;
            throw e;
        }
    }

    /** El título de lo que suena, en cuanto empieza. */
    private void reloj(Reproductor r, String l) {
        for (int i = 0; i < 6 && actual == r; i++) {
            try {
                titula(new JSONObject(red.pide(base, "/api/estado?l=" + l)));
                return;
            } catch (Exception x) {
                try { Thread.sleep(1000); } catch (InterruptedException y) { return; }
            }
        }
    }

    /** Mientras suena, mantiene el título y, de paso, viva la sesión de acceso. */
    private void mira(Thread t) {
        while (quiero && bucle == t) {
            try {
                Thread.sleep(10_000);
                if (estado.equals("sonando")) titula(new JSONObject(red.pide(base, "/api/estado?l=" + idioma(this))));
            } catch (InterruptedException e) {
                return;
            } catch (Exception ignored) { }
        }
    }

    private void titula(JSONObject e) throws Exception {
        JSONArray l = e.getJSONArray("linea");
        double t = instante();
        String x = null;
        for (int i = 0; i < l.length(); i++)
            if (x == null || t < 0 || l.getJSONObject(i).getDouble("entra") <= t) x = l.getJSONObject(i).getString("titulo");
        if (x != null && !x.equals(titulo)) {
            titulo = x;
            hilo.post(() -> pinta(estado));
        }
    }

    private void pideEntrar() {
        suelta();
        pinta("entrar");
        stopForeground(true);
        Notification.Builder n = Build.VERSION.SDK_INT >= 26 ? new Notification.Builder(this, "entrar") : new Notification.Builder(this);
        getSystemService(NotificationManager.class).notify(ENTRAR, n.setSmallIcon(R.drawable.ic_radio).setContentTitle("Radio Slop")
                .setContentText("Tap to sign in again and keep listening.").setContentIntent(abrir()).setAutoCancel(true).build());
    }

    // -- Notificación y sesión
    private PendingIntent abrir() {
        return PendingIntent.getActivity(this, 0, new Intent(this, MainActivity.class), PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
    }

    private PendingIntent orden(String que) {
        Intent i = new Intent(this, RadioService.class).setAction(que);
        return Build.VERSION.SDK_INT >= 26 ? PendingIntent.getForegroundService(this, que.hashCode(), i, PendingIntent.FLAG_IMMUTABLE)
                : PendingIntent.getService(this, que.hashCode(), i, PendingIntent.FLAG_IMMUTABLE);
    }

    private void pinta(String e) {
        if (saltando && (e.equals("conectando") || e.equals("cortada"))) e = "sonando";
        estado = e;
        hilo.post(() -> {
            boolean va = quiero;
            sesion.setPlaybackState(new PlaybackState.Builder().setActions(PlaybackState.ACTION_PLAY | PlaybackState.ACTION_PAUSE | PlaybackState.ACTION_PLAY_PAUSE | PlaybackState.ACTION_STOP)
                    .setState(!va ? PlaybackState.STATE_PAUSED : estado.equals("sonando") ? PlaybackState.STATE_PLAYING : PlaybackState.STATE_BUFFERING, PlaybackState.PLAYBACK_POSITION_UNKNOWN, 1).build());
            sesion.setMetadata(new MediaMetadata.Builder().putString(MediaMetadata.METADATA_KEY_TITLE, titulo).putString(MediaMetadata.METADATA_KEY_ARTIST, "Radio Slop")
                    .putBitmap(MediaMetadata.METADATA_KEY_ART, BitmapFactory.decodeResource(getResources(), R.drawable.portada)).build());
            if (va || estado.equals("parada")) getSystemService(NotificationManager.class).notify(AVISO, aviso());
        });
    }

    private Notification aviso() {
        Notification.Builder n = Build.VERSION.SDK_INT >= 26 ? new Notification.Builder(this, "suena") : new Notification.Builder(this);
        n.setSmallIcon(R.drawable.ic_radio).setContentTitle(titulo).setContentText("Radio Slop").setContentIntent(abrir()).setOngoing(quiero)
                .setVisibility(Notification.VISIBILITY_PUBLIC).setShowWhen(false)
                .setLargeIcon(BitmapFactory.decodeResource(getResources(), R.drawable.portada))
                .addAction(new Notification.Action.Builder(android.graphics.drawable.Icon.createWithResource(this, quiero ? android.R.drawable.ic_media_pause : android.R.drawable.ic_media_play),
                        quiero ? "Stop" : "Listen", orden(quiero ? PARA : SUENA)).build())
                .setStyle(new Notification.MediaStyle().setMediaSession(sesion.getSessionToken()).setShowActionsInCompactView(0));
        return n.build();
    }

    private void primerPlano() {
        if (Build.VERSION.SDK_INT >= 29) startForeground(AVISO, aviso(), ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PLAYBACK);
        else startForeground(AVISO, aviso());
    }

    @Override
    public void onDestroy() {
        suelta();
        estado = "parada";
        hilo.removeCallbacksAndMessages(null);
        getSystemService(ConnectivityManager.class).unregisterNetworkCallback(cambios);
        unregisterReceiver(auriculares);
        sesion.release();
        getSystemService(NotificationManager.class).cancel(AVISO);
    }

    @Override
    public IBinder onBind(Intent i) {
        return null;
    }
}
