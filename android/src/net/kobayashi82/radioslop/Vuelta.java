package net.kobayashi82.radioslop;

import android.bluetooth.BluetoothA2dp;
import android.bluetooth.BluetoothDevice;
import android.bluetooth.BluetoothProfile;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.media.AudioManager;
import android.util.Log;
import android.view.KeyEvent;

/**
 * Sigue sonando al volver al coche: si la radio se paró al perder un Bluetooth, vuelve cuando se conecta ese mismo.
 * También atiende el botón de reproducir del coche con la app cerrada.
 */
public class Vuelta extends BroadcastReceiver {
    private static final long MARGEN = 30_000;

    private static SharedPreferences notas(Context c) {
        return c.getSharedPreferences("vuelta", Context.MODE_PRIVATE);
    }

    /** Se ha parado sola (se fue el altavoz) o la ha parado el coche; algunos mandan pausa justo antes de irse. */
    static void cortada(Context c) {
        notas(c).edit().putLong("cortada", System.currentTimeMillis()).apply();
    }

    /** La ha parado la persona o ya suena: no hay nada que retomar. */
    static void olvida(Context c) {
        notas(c).edit().clear().apply();
    }

    @Override
    public void onReceive(Context c, Intent i) {
        String a = i.getAction();
        if (Intent.ACTION_MEDIA_BUTTON.equals(a)) boton(c, i);
        else if (BluetoothA2dp.ACTION_CONNECTION_STATE_CHANGED.equals(a)) bluetooth(c, i);
    }

    private void boton(Context c, Intent i) {
        KeyEvent k = i.getParcelableExtra(Intent.EXTRA_KEY_EVENT);
        if (k == null || k.getAction() != KeyEvent.ACTION_DOWN || k.getRepeatCount() > 0) return;
        int t = k.getKeyCode();
        if (t == KeyEvent.KEYCODE_MEDIA_PLAY || t == KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE || t == KeyEvent.KEYCODE_HEADSETHOOK)
            lanza(c, t == KeyEvent.KEYCODE_MEDIA_PLAY ? RadioService.SUENA : RadioService.ALTERNA);
    }

    private void bluetooth(Context c, Intent i) {
        BluetoothDevice d = i.getParcelableExtra(BluetoothDevice.EXTRA_DEVICE);
        if (d == null) return;
        String quien = d.getAddress();
        SharedPreferences n = notas(c);
        int e = i.getIntExtra(BluetoothProfile.EXTRA_STATE, -1);
        if (e == BluetoothProfile.STATE_DISCONNECTED) {
            // El aviso de que se va el altavoz y este llegan en cualquier orden.
            boolean hace_poco = System.currentTimeMillis() - n.getLong("cortada", 0) < MARGEN;
            if (hace_poco || RadioService.quiere()) n.edit().putString("esperando", quien).apply();
        } else if (e == BluetoothProfile.STATE_CONNECTED && quien.equals(n.getString("esperando", null))) {
            AudioManager m = c.getSystemService(AudioManager.class);
            if (m.isMusicActive() && !RadioService.quiere()) return; // ya está con otra cosa
            lanza(c, RadioService.VUELVE);
        }
    }

    private void lanza(Context c, String orden) {
        try {
            RadioService.orden(c.getApplicationContext(), orden);
        } catch (RuntimeException e) { // Android no deja arrancar desde segundo plano
            Log.w("RadioSlop", "No se puede seguir sonando", e);
        }
    }
}
