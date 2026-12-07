package net.kobayashi82.radioslop;

import android.media.AudioAttributes;
import android.media.AudioFormat;
import android.media.AudioTrack;
import android.media.MediaCodec;
import android.media.MediaFormat;

import java.io.ByteArrayOutputStream;
import java.io.DataInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.TimeUnit;

/**
 * El directo: baja Ogg Opus, lo descodifica y lo suena. Si la red se corta, vuelve a conectar por su cuenta y pide
 * seguir justo donde se quedó; mientras tanto suena lo que ya tenía, así que un corte corto ni se nota.
 */
final class Reproductor {
    static final int SR = 48000;
    private static final double PAQUETE = 0.02; // lo que dura cada paquete Opus del codificador

    interface Aviso {
        void empieza();
        /** Se ha quedado sin nada que sonar. */
        void corte();
        void vuelve();
    }

    /** Abre el directo; desde < 0, como quien entra; si no, a partir de ese instante de la emisión. */
    interface Conector {
        HttpURLConnection abre(double desde) throws IOException;
    }

    private static final class Paquete {
        final byte[] b;
        final double t; // instante de la emisión en que empieza; -1 en las cabeceras
        Paquete(byte[] b, double t) { this.b = b; this.t = t; }
    }

    private final ArrayBlockingQueue<Paquete> paquetes = new ArrayBlockingQueue<>(3000); // un minuto
    private final Conector conector;
    private final Object reloj = new Object();
    private volatile HttpURLConnection conexion;
    private volatile boolean fin;
    private volatile IOException fallo; // solo lo que no se arregla reconectando
    private int cabeceras; // las dos primeras, de la primera conexión que las trae
    private volatile AudioTrack pista;
    private volatile float volumen = 1;
    private long cabezaAntes;
    private long vueltas;
    // Dónde empieza cada tramo seguido: segundo del altavoz -> instante de la emisión.
    private final List<double[]> tramos = new ArrayList<>();
    // Lo escrito en los últimos segundos, para pintar las barras de lo que suena y no de lo que acaba de llegar.
    private static final int ANILLO = 1 << 18;
    private final short[] anillo = new short[ANILLO];
    private volatile long escritos;
    private long cabeza, cabezaHora;
    private final double[] suave = new double[128];

    Reproductor(Conector conector) {
        this.conector = conector;
    }

    void para() {
        fin = true;
        HttpURLConnection c = conexion;
        if (c != null) c.disconnect();
        despierta();
    }

    /** Ha cambiado la red: se suelta la conexión y se sigue por la nueva, sin perder lo que había. */
    void reconecta() {
        HttpURLConnection c = conexion;
        if (c != null) c.disconnect();
        despierta();
    }

    /** Hay red otra vez: que no espere a su turno para reintentar. */
    void despierta() {
        synchronized (reloj) { reloj.notifyAll(); }
    }

    void volumen(float v) {
        volumen = v;
        AudioTrack p = pista;
        if (p != null) try { p.setVolume(v); } catch (IllegalStateException ignored) { }
    }

    /** Segundos que han salido por el altavoz. */
    synchronized double sonado() {
        AudioTrack p = pista;
        if (p == null) return 0;
        long c;
        try {
            c = p.getPlaybackHeadPosition() & 0xffffffffL;
        } catch (IllegalStateException e) {
            return 0;
        }
        if (c < cabezaAntes) vueltas += 1L << 32;
        cabezaAntes = c;
        return (vueltas + c) / (double) SR;
    }

    /** Instante de la emisión que se oye, o -1. */
    double instante() {
        double s = sonado();
        synchronized (tramos) {
            for (int i = tramos.size() - 1; i >= 0; i--) {
                double[] t = tramos.get(i);
                if (t[0] <= s || i == 0) return t[1] + Math.max(0, s - t[0]);
            }
        }
        return -1;
    }

    /** Suena hasta que se para o hay que volver a entrar. */
    void suena(Aviso aviso) throws IOException {
        Thread baja = new Thread(this::descarga, "baja");
        baja.start();
        MediaCodec cod = null;
        AudioTrack p = null;
        try {
            byte[] cabeza = saca().b;
            saca(); // etiquetas
            if (cabeza.length < 19 || cabeza[0] != 'O' || cabeza[4] != 'H') throw new IOException("no es Opus");
            int preskip = (cabeza[10] & 255) | (cabeza[11] & 255) << 8;
            MediaFormat f = MediaFormat.createAudioFormat(MediaFormat.MIMETYPE_AUDIO_OPUS, SR, 2);
            f.setByteBuffer("csd-0", ByteBuffer.wrap(cabeza));
            f.setByteBuffer("csd-1", ns(preskip * 1_000_000_000L / SR));
            f.setByteBuffer("csd-2", ns(80_000_000L));
            cod = MediaCodec.createDecoderByType(MediaFormat.MIMETYPE_AUDIO_OPUS);
            cod.configure(f, null, null, 0);
            cod.start();
            int min = AudioTrack.getMinBufferSize(SR, AudioFormat.CHANNEL_OUT_STEREO, AudioFormat.ENCODING_PCM_16BIT);
            p = new AudioTrack(
                    new AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA).setContentType(AudioAttributes.CONTENT_TYPE_MUSIC).build(),
                    new AudioFormat.Builder().setSampleRate(SR).setChannelMask(AudioFormat.CHANNEL_OUT_STEREO).setEncoding(AudioFormat.ENCODING_PCM_16BIT).build(),
                    Math.max(min * 2, SR * 4), AudioTrack.MODE_STREAM, 0); // un segundo
            p.setVolume(volumen);
            pista = p;
            p.play();
            boolean avisado = false, cortada = false;
            MediaCodec.BufferInfo info = new MediaCodec.BufferInfo();
            Paquete espera = null;
            long t = 0, dado = System.nanoTime(), llega = 0;
            double sigue = -1; // instante que toca si no hay salto
            byte[] pcm = new byte[0];
            while (!fin) {
                if (espera == null) espera = paquetes.poll(5, TimeUnit.MILLISECONDS);
                if (fallo != null && paquetes.isEmpty() && espera == null) throw fallo;
                long ahora = System.nanoTime();
                if (espera != null && espera.t < 0) { espera = null; continue; } // cabeceras de una reconexión
                if (!cortada && avisado && espera == null && ahora - dado > 1_500_000_000L) {
                    // Sin nada que sonar: se calla y junta un poco antes de seguir, para no ir a trompicones.
                    cortada = true;
                    llega = 0;
                    p.pause();
                    aviso.corte();
                }
                if (cortada && espera != null) {
                    if (llega == 0) llega = ahora;
                    if (paquetes.size() < 150 && ahora - llega < 4_000_000_000L) {
                        Thread.sleep(20);
                        continue;
                    }
                    cortada = false;
                    p.play();
                    aviso.vuelve();
                }
                if (espera != null) {
                    int i = cod.dequeueInputBuffer(5000);
                    if (i >= 0) {
                        ByteBuffer b = cod.getInputBuffer(i);
                        b.clear();
                        b.put(espera.b);
                        cod.queueInputBuffer(i, 0, espera.b.length, t, 0);
                        if (sigue < 0 || Math.abs(espera.t - sigue) > 0.05)
                            synchronized (tramos) {
                                tramos.add(new double[]{t / 1e6, espera.t});
                                if (tramos.size() > 20) tramos.remove(0);
                            }
                        sigue = espera.t + PAQUETE;
                        t += 20000;
                        espera = null;
                        dado = ahora;
                    }
                }
                int o = cod.dequeueOutputBuffer(info, 2000);
                if (o >= 0) {
                    ByteBuffer b = cod.getOutputBuffer(o);
                    b.position(info.offset);
                    if (pcm.length < info.size) pcm = new byte[info.size];
                    b.get(pcm, 0, info.size);
                    cod.releaseOutputBuffer(o, false);
                    guarda(pcm, info.size);
                    for (int w = 0; w < info.size && !fin; ) {
                        int n = p.write(pcm, w, info.size - w);
                        if (n < 0) throw new IOException("AudioTrack " + n);
                        w += n;
                    }
                    if (!avisado && info.size > 0) {
                        avisado = true;
                        aviso.empieza();
                    }
                }
            }
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        } catch (IllegalStateException e) {
            if (!fin) throw new IOException(e);
        } finally {
            para();
            pista = null;
            if (p != null) try { p.pause(); p.flush(); p.release(); } catch (IllegalStateException ignored) { }
            if (cod != null) try { cod.stop(); cod.release(); } catch (IllegalStateException ignored) { }
        }
    }

    private Paquete saca() throws IOException, InterruptedException {
        while (!fin) {
            Paquete b = paquetes.poll(100, TimeUnit.MILLISECONDS);
            if (b != null) return b;
            if (fallo != null) throw fallo;
        }
        throw new InterruptedException();
    }

    private static ByteBuffer ns(long v) {
        ByteBuffer b = ByteBuffer.allocateDirect(8).order(ByteOrder.nativeOrder());
        b.putLong(v).flip();
        return b;
    }

    /** Conecta, y vuelve a conectar cada vez que se corta, pidiendo seguir tras lo último que llegó entero. */
    private void descarga() {
        double ultimo = -1;
        int fallos = 0;
        while (!fin) {
            HttpURLConnection c = null;
            try {
                c = conector.abre(ultimo);
                conexion = c;
                if (fin) break;
                double antes = ultimo;
                ultimo = lee(c, ultimo);
                if (ultimo != antes) fallos = 0;
            } catch (Red.HayQueEntrar x) {
                fallo = x;
                return;
            } catch (IOException ignored) { // sin red, o el servidor no contesta: se reintenta
            } catch (InterruptedException x) {
                return;
            } catch (Exception x) {
                fallo = new IOException(x);
                return;
            } finally {
                if (c != null) c.disconnect();
                conexion = null;
            }
            if (fin) break;
            // Primero enseguida; luego cada vez más espaciado, hasta 5 s. Si vuelve la red, se adelanta.
            long ms = fallos == 0 ? 0 : Math.min(5000, 250L << Math.min(5, fallos));
            fallos++;
            if (ms > 0) synchronized (reloj) {
                try { reloj.wait(ms); } catch (InterruptedException x) { return; }
            }
        }
    }

    /** Parte las páginas Ogg en paquetes. Una página entra entera o no entra, para empalmar sin repetir ni perder. */
    private double lee(HttpURLConnection c, double ultimo) throws IOException, InterruptedException {
        try (InputStream e = c.getInputStream()) {
            DataInputStream d = new DataInputStream(new java.io.BufferedInputStream(e, 8192));
            byte[] cab = new byte[27];
            ByteArrayOutputStream resto = new ByteArrayOutputStream();
            List<byte[]> pagina = new ArrayList<>();
            while (!fin) {
                try {
                    d.readFully(cab);
                } catch (IOException x) {
                    return ultimo;
                }
                if (cab[0] != 'O' || cab[1] != 'g' || cab[2] != 'g' || cab[3] != 'S') throw new IOException("Ogg roto");
                long granulo = 0;
                for (int i = 13; i >= 6; i--) granulo = granulo << 8 | (cab[i] & 255);
                byte[] tabla = new byte[cab[26] & 255];
                pagina.clear();
                try {
                    d.readFully(tabla);
                    for (byte x : tabla) {
                        int n = x & 255;
                        byte[] b = new byte[n];
                        d.readFully(b);
                        resto.write(b, 0, n);
                        if (n < 255) {
                            pagina.add(resto.toByteArray());
                            resto.reset();
                        }
                    }
                } catch (IOException x) {
                    return ultimo; // página a medias: se pide otra vez entera
                }
                if (granulo == 0) { // cabeceras: el descodificador solo las quiere una vez
                    for (byte[] b : pagina) if (cabeceras < 2) { mete(new Paquete(b, -1)); cabeceras++; }
                    continue;
                }
                double finPagina = granulo / (double) SR;
                // Ya la tenía. Si viene de mucho antes es que el servidor ha vuelto a arrancar: se acepta.
                if (finPagina <= ultimo + 0.001 && finPagina > ultimo - 120) continue;
                for (int i = 0; i < pagina.size(); i++) mete(new Paquete(pagina.get(i), finPagina - (pagina.size() - i) * PAQUETE));
                ultimo = finPagina;
            }
        }
        return ultimo;
    }

    private void mete(Paquete p) throws IOException, InterruptedException {
        while (!fin && !paquetes.offer(p, 1, TimeUnit.SECONDS)) { }
    }

    // -- Barras
    private void guarda(byte[] pcm, int n) {
        long e = escritos;
        for (int i = 0; i + 3 < n; i += 4) anillo[(int) (e++ & ANILLO - 1)] = (short) ((pcm[i] & 255) | pcm[i + 1] << 8);
        escritos = e;
    }

    /** Muestra que suena ahora. El sistema la cuenta a saltos: entre salto y salto se sigue con el reloj. */
    private long sonando() {
        long c = (long) (sonado() * SR), ahora = System.nanoTime();
        if (c != cabeza) {
            long iba = cabeza + (ahora - cabezaHora) * SR / 1_000_000_000L;
            // Los saltos pequeños no se corrigen de golpe, para que no tiemble.
            cabeza = Math.abs(iba - c) < SR / 5 ? iba + (c - iba) / 8 : c;
            cabezaHora = ahora;
        }
        return Math.min(escritos, cabeza + Math.min(SR / 2, (ahora - cabezaHora) * SR / 1_000_000_000L));
    }

    /** 128 alturas de 0 a 255, como las del analizador del navegador. */
    synchronized String bandas() {
        final int N = 256;
        double[] re = new double[N], im = new double[N];
        long fin = sonando();
        if (fin < N || escritos - fin > ANILLO - N) return "";
        for (int i = 0; i < N; i++) re[i] = anillo[(int) (fin - N + i & ANILLO - 1)] / 32768.0 * (0.5 - 0.5 * Math.cos(2 * Math.PI * i / N));
        for (int i = 1, j = 0; i < N; i++) {
            int k = N >> 1;
            for (; (j & k) != 0; k >>= 1) j ^= k;
            j ^= k;
            if (i < j) { double x = re[i]; re[i] = re[j]; re[j] = x; }
        }
        for (int l = 2; l <= N; l <<= 1) {
            double a = -2 * Math.PI / l;
            for (int i = 0; i < N; i += l)
                for (int k = 0; k < l / 2; k++) {
                    double c = Math.cos(a * k), s = Math.sin(a * k), x = re[i + k + l / 2], y = im[i + k + l / 2];
                    double u = x * c - y * s, v = x * s + y * c;
                    re[i + k + l / 2] = re[i + k] - u;
                    im[i + k + l / 2] = im[i + k] - v;
                    re[i + k] += u;
                    im[i + k] += v;
                }
        }
        StringBuilder b = new StringBuilder(128);
        for (int i = 0; i < 128; i++) {
            suave[i] = 0.7 * suave[i] + 0.3 * Math.hypot(re[i], im[i]) / N;
            double db = 20 * Math.log10(suave[i] + 1e-9);
            b.append((char) Math.max(1, Math.min(255, (int) ((db + 95) / 70 * 255))));
        }
        return b.toString();
    }
}
