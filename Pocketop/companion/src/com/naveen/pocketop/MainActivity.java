package com.naveen.pocketop;

import android.app.Activity;
import android.os.Bundle;
import android.view.Gravity;
import android.widget.TextView;

public class MainActivity extends Activity {
    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        TextView text = new TextView(this);
        text.setText("Pocketop Companion is ready.\n\nIt sends app icons to your PC and switches the flashlight, over USB debugging only.");
        text.setTextSize(18);
        text.setGravity(Gravity.CENTER);
        text.setPadding(60, 60, 60, 60);
        setContentView(text);
    }
}
