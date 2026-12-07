package fr.soundlive.tv.installtest;

import android.app.Activity;
import android.os.Build;
import android.os.Bundle;
import android.os.Process;
import android.view.Gravity;
import android.widget.TextView;

public final class MainActivity extends Activity {
    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        TextView text = new TextView(this);
        text.setGravity(Gravity.CENTER);
        text.setTextSize(20);
        text.setText("Installation réussie\n\nAndroid " + Build.VERSION.RELEASE +
            " — API " + Build.VERSION.SDK_INT +
            "\nABI : " + String.join(", ", Build.SUPPORTED_ABIS) +
            "\nProcessus : " + (Process.is64Bit() ? "64 bits" : "32 bits"));
        setContentView(text);
    }
}
