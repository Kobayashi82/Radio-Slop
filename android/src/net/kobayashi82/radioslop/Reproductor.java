package net.kobayashi82.radioslop;

import android.media.AudioAttributes;
import android.media.AudioFormat;
import android.media.AudioTrack;
import android.media.MediaCodec;
import android.media.MediaFormat;

import java.io.ByteArrayOutputStream;
import java.io.DataInputStream;
import java.io.EOFException;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.TimeUnit;

/** El directo: baja Ogg Opus, lo descodifica y lo suena. Una conexión por objeto. */
final class Reproductor {
    static final int SR = 48000;

    interface Aviso {
        void empieza();
    }

    private final ArrayBlockingQueue<byte[]> paquetes = new ArrayBlockingQueue<>(3000); // un minuto
    private final HttpURLConnection conexion;
    private volatile boolean fin;
    private volatile IOException fallo;
    private volatile AudioTrack pista;
    private volatile float volumen = 1;
    private long cabezaAntes;
    private long vueltas;
    // Lo escrito en los últimos segundos, para pintar las barras de lo que suena y no de lo que acaba de llegar.
    private static final int ANILLO = 1 << 18;
    private final short[] anillo = new short[ANILLO];
    private volatile long escritos;
    private long cabeza, cabezaHora;
    private final double[] suave = new double[128];

    Reproductor(HttpURLConnection conexion) {
        this.conexion = conexion;
    }

    void para() {
        fin = true;
        conexion.disconnect();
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

    /** Suena hasta que se para o se corta. */
    void suena(Aviso aviso) throws IOException {
        Thread baja = new Thread(this::descarga, "baja");
        baja.start();
        MediaCodec cod = null;
        AudioTrack p = null;
        try {
            byte[] cabeza = saca();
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
            boolean avisado = false;
            MediaCodec.BufferInfo info = new MediaCodec.BufferInfo();
            byte[] espera = null;
            long t = 0;
            byte[] pcm = new byte[0];
            while (!fin) {
                if (espera == null) espera = paquetes.poll(5, TimeUnit.MILLISECONDS);
                if (espera == null && fallo != null && paquetes.isEmpty()) throw fallo;
                if (espera != null) {
                    int i = cod.dequeueInputBuffer(5000);
                    if (i >= 0) {
                        ByteBuffer b = cod.getInputBuffer(i);
                        b.clear();
                        b.put(espera);
                        cod.queueInputBuffer(i, 0, espera.length, t, 0);
                        t += 20000;
                        espera = null;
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

    private byte[] saca() throws IOException, InterruptedException {
        while (!fin) {
            byte[] b = paquetes.poll(100, TimeUnit.MILLISECONDS);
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

    /** Parte las páginas Ogg en paquetes. */
    private void descarga() {
        try (InputStream e = conexion.getInputStream()) {
            DataInputStream d = new DataInputStream(new java.io.BufferedInputStream(e, 8192));
            byte[] cab = new byte[27];
            ByteArrayOutputStream resto = new ByteArrayOutputStream();
            while (!fin) {
                d.readFully(cab);
                if (cab[0] != 'O' || cab[1] != 'g' || cab[2] != 'g' || cab[3] != 'S') throw new IOException("Ogg roto");
                byte[] tabla = new byte[cab[26] & 255];
                d.readFully(tabla);
                for (byte x : tabla) {
                    int n = x & 255;
                    byte[] b = new byte[n];
                    d.readFully(b);
                    resto.write(b, 0, n);
                    if (n < 255) {
                        if (!paquetes.offer(resto.toByteArray(), 20, TimeUnit.SECONDS)) throw new IOException("cola llena");
                        resto.reset();
                    }
                }
            }
        } catch (EOFException x) {
            fallo = x;
        } catch (IOException x) {
            fallo = x;
        } catch (Exception x) {
            fallo = new IOException(x);
        }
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
