package fr.soundlive.dockupdate;

import android.app.Activity;
import android.content.Intent;
import android.os.Bundle;
import android.os.SystemClock;
import android.util.Log;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.TextView;
import com.hoho.android.usbserial.driver.UsbSerialDriver;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;

public final class UpdateActivity extends Activity {
    private static final String TAG = "SoundLiveDockUpdate";
    private static final int TARGET = 9;
    private DockSerial dock;
    private Button update;
    private Button open;
    private TextView status;
    private ProgressBar progress;

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        dock = new DockSerial(this);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        var layout = new LinearLayout(this);
        layout.setOrientation(LinearLayout.VERTICAL);
        int pad = Math.round(24 * getResources().getDisplayMetrics().density);
        layout.setPadding(pad, pad, pad, pad);
        var title = new TextView(this);
        title.setTextSize(24);
        title.setText("ESP32 · V9 simulation");
        layout.addView(title);
        status = new TextView(this);
        status.setText("Test PTZ sans servos. Garde le dock branché en USB pendant la mise à jour.");
        layout.addView(status);
        progress = new ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal);
        progress.setMax(100);
        layout.addView(progress);
        update = new Button(this);
        update.setText("Installer ou vérifier la V9");
        update.setOnClickListener(v -> {
            update.setEnabled(false);
            open.setEnabled(false);
            progress.setProgress(0);
            new Thread(this::updateDock, "USB firmware update").start();
        });
        layout.addView(update);
        open = new Button(this);
        open.setText("Ouvrir SoundLive Camera");
        open.setOnClickListener(v -> startActivity(new Intent().setClassName(
            "fr.soundlive.camera", "fr.soundlive.camera.MainActivity")));
        layout.addView(open);
        setContentView(layout);
    }

    @Override public void onBackPressed() {
        if (update.isEnabled()) super.onBackPressed();
    }

    private byte[] asset(String name) throws IOException {
        try (InputStream input = getAssets().open(name);
             var bytes = new ByteArrayOutputStream()) {
            byte[] buffer = new byte[8192];
            for (int count; (count = input.read(buffer)) != -1;) {
                bytes.write(buffer, 0, count);
            }
            return bytes.toByteArray();
        }
    }

    private UsbSerialDriver findDock() throws IOException {
        var matches = new ArrayList<UsbSerialDriver>();
        for (var driver : dock.devices()) {
            var usb = driver.getDevice();
            if (usb.getVendorId() == 0x303a && usb.getProductId() == 0x1001) {
                matches.add(driver);
            }
        }
        if (matches.size() != 1) throw new IOException("Un seul ESP32-S3 doit être connecté au dock.");
        return matches.get(0);
    }

    private void updateDock() {
        try {
            if (!dock.connect(findDock())) {
                report("Autorise l’accès USB dans Android, puis appuie de nouveau sur le bouton.");
                return;
            }
            String initialStatus = dock.verify();
            int current = dock.firmwareVersion();
            if (current == TARGET) {
                confirmSimulation(initialStatus);
                return;
            }
            if (current != 8) throw new IOException("La V8 USB est requise. Version détectée V" + current + ".");
            byte[] image = asset("dock_s21fe.ino.bin");
            String md5 = new String(asset("firmware.md5"), StandardCharsets.US_ASCII).trim();
            dock.updateFirmware(image, TARGET, md5,
                value -> runOnUiThread(() -> progress.setProgress(value)), this::report);
            report("Image acceptée. Attente du redémarrage de l’ESP32…");
            long deadline = SystemClock.elapsedRealtime() + 30000;
            while (SystemClock.elapsedRealtime() < deadline) {
                SystemClock.sleep(750);
                try {
                    var driver = findDock();
                    if (!dock.hasPermission(driver)) continue;
                    if (!dock.connect(driver)) continue;
                    String state = dock.verify();
                    if (dock.firmwareVersion() == TARGET) {
                        confirmSimulation(state);
                        return;
                    }
                } catch (IOException e) {
                    dock.close();
                }
            }
            report("Transfert accepté. Appuie sur « Installer ou vérifier la V9 » pour relire la version après redémarrage.");
        } catch (Exception e) {
            report(e.toString());
        } finally {
            dock.close();
            runOnUiThread(() -> {
                update.setEnabled(true);
                open.setEnabled(true);
            });
        }
    }

    private void confirmSimulation(String state) {
        if (state.matches(".* simulation=1( |$).*")) {
            report("V9 confirmée · simulation active · sorties PWM désactivées.");
            runOnUiThread(() -> progress.setProgress(100));
        } else {
            report("V9 détectée. Le mode simulation n’a pas été confirmé.");
        }
    }

    private void report(String message) {
        Log.i(TAG, message);
        runOnUiThread(() -> status.setText(message));
    }
}
