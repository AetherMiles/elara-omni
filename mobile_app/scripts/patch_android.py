"""Patch generated Capacitor Android project for true Edge-to-Edge fullscreen & camera QR."""

from __future__ import annotations

import json
import re
from pathlib import Path

MAIN_ACTIVITY_JAVA = """package ai.elara.omni;

import android.graphics.Color;
import android.os.Build;
import android.os.Bundle;
import android.view.View;
import android.view.Window;
import android.view.WindowManager;
import android.webkit.JavascriptInterface;
import android.webkit.WebView;
import androidx.core.graphics.Insets;
import androidx.core.view.ViewCompat;
import androidx.core.view.WindowCompat;
import androidx.core.view.WindowInsetsCompat;
import androidx.core.view.WindowInsetsControllerCompat;
import com.getcapacitor.BridgeActivity;

public class MainActivity extends BridgeActivity {
    private volatile int insetTopDp = 0;
    private volatile int insetBottomDp = 0;
    private volatile boolean darkTheme = false;
    private volatile boolean immersiveHidden = false;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        configureEdgeToEdge();
        setupInsetsAndBridge();
    }

    @Override
    public void onResume() {
        super.onResume();
        applySystemBarAppearance();
        pushInsetsToWeb();
    }

    private void configureEdgeToEdge() {
        Window window = getWindow();
        WindowCompat.setDecorFitsSystemWindows(window, false);
        window.clearFlags(
                WindowManager.LayoutParams.FLAG_TRANSLUCENT_STATUS
                        | WindowManager.LayoutParams.FLAG_TRANSLUCENT_NAVIGATION
        );
        window.addFlags(WindowManager.LayoutParams.FLAG_DRAWS_SYSTEM_BAR_BACKGROUNDS);
        window.setStatusBarColor(Color.TRANSPARENT);
        window.setNavigationBarColor(Color.TRANSPARENT);
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
            WindowManager.LayoutParams lp = window.getAttributes();
            lp.layoutInDisplayCutoutMode =
                    WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES;
            window.setAttributes(lp);
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            window.setNavigationBarContrastEnforced(false);
        }
        applySystemBarAppearance();
    }

    private void applySystemBarAppearance() {
        Window window = getWindow();
        View decor = window.getDecorView();
        WindowInsetsControllerCompat ctrl = WindowCompat.getInsetsController(window, decor);
        if (ctrl == null) {
            return;
        }
        ctrl.setAppearanceLightStatusBars(!darkTheme);
        ctrl.setAppearanceLightNavigationBars(!darkTheme);
        ctrl.setSystemBarsBehavior(
                WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
        );
        if (immersiveHidden) {
            ctrl.hide(WindowInsetsCompat.Type.systemBars());
        } else {
            ctrl.show(WindowInsetsCompat.Type.systemBars());
        }
    }

    private void setupInsetsAndBridge() {
        View root = findViewById(android.R.id.content);
        if (root != null) {
            ViewCompat.setOnApplyWindowInsetsListener(root, (v, insets) -> {
                Insets bars = insets.getInsets(
                        WindowInsetsCompat.Type.systemBars()
                                | WindowInsetsCompat.Type.displayCutout()
                );
                Insets ime = insets.getInsets(WindowInsetsCompat.Type.ime());
                float density = Math.max(1f, getResources().getDisplayMetrics().density);
                insetTopDp = Math.round(bars.top / density);
                insetBottomDp = ime.bottom > 0 ? 0 : Math.round(bars.bottom / density);
                v.setPadding(0, 0, 0, ime.bottom);
                pushInsetsToWeb();
                return insets;
            });
            ViewCompat.requestApplyInsets(root);
        }
        if (this.bridge != null && this.bridge.getWebView() != null) {
            WebView wv = this.bridge.getWebView();
            wv.setBackgroundColor(Color.parseColor("#EBF1FE"));
            wv.addJavascriptInterface(new SystemBarsBridge(), "ElaraSystemBars");
        }
    }

    private void pushInsetsToWeb() {
        if (this.bridge == null || this.bridge.getWebView() == null) {
            return;
        }
        final int top = insetTopDp;
        final int bottom = insetBottomDp;
        final WebView wv = this.bridge.getWebView();
        wv.post(() -> {
            String js = "try{"
                    + "document.documentElement.style.setProperty('--native-inset-top','"
                    + top + "px');"
                    + "document.documentElement.style.setProperty('--native-inset-bottom','"
                    + bottom + "px');"
                    + "if(window.__elaraApplyInsets)window.__elaraApplyInsets("
                    + top + "," + bottom + ");"
                    + "}catch(e){}";
            wv.evaluateJavascript(js, null);
        });
    }

    private final class SystemBarsBridge {
        @JavascriptInterface
        public String getInsetsJson() {
            return "{\\"top\\":" + insetTopDp
                    + ",\\"bottom\\":" + insetBottomDp
                    + ",\\"immersive\\":" + (immersiveHidden ? "true" : "false")
                    + ",\\"isNative\\":true}";
        }

        @JavascriptInterface
        public void setDarkTheme(final boolean dark) {
            darkTheme = dark;
            runOnUiThread(() -> {
                applySystemBarAppearance();
                if (bridge != null && bridge.getWebView() != null) {
                    bridge.getWebView().setBackgroundColor(
                            Color.parseColor(dark ? "#1D222C" : "#EBF1FE")
                    );
                }
            });
        }

        @JavascriptInterface
        public void setImmersive(final boolean hideBars) {
            immersiveHidden = hideBars;
            runOnUiThread(() -> {
                applySystemBarAppearance();
                pushInsetsToWeb();
            });
        }
    }
}
"""


def patch_android_project(mobile_dir: Path) -> None:
    """Apply version, permissions, transparent bars & edge-to-edge MainActivity patches."""
    version = json.loads((mobile_dir / "package.json").read_text(encoding="utf-8"))["version"]
    major, minor, patch = map(int, version.split("."))
    code = major * 1000000 + minor * 1000 + patch

    gradle = mobile_dir / "android" / "app" / "build.gradle"
    g_txt = gradle.read_text(encoding="utf-8")
    g_txt, c = re.subn(r"versionCode\s+\d+", f"versionCode {code}", g_txt)
    g_txt, n = re.subn(r'versionName\s+"[^"]+"', f'versionName "{version}"', g_txt)
    if c != 1 or n != 1:
        raise RuntimeError(f"Unexpected build.gradle replacements: code={c}, name={n}")
    gradle.write_text(g_txt, encoding="utf-8")

    manifest = mobile_dir / "android" / "app" / "src" / "main" / "AndroidManifest.xml"
    m_txt = manifest.read_text(encoding="utf-8")
    if "usesCleartextTraffic" not in m_txt:
        m_txt = m_txt.replace(
            "<application", '<application android:usesCleartextTraffic="true"', 1
        )
    if "android:windowSoftInputMode" not in m_txt and "<activity" in m_txt:
        m_txt = m_txt.replace(
            "<activity", '<activity android:windowSoftInputMode="adjustResize"', 1
        )
    for perm in ("android.permission.RECORD_AUDIO", "android.permission.CAMERA"):
        if perm not in m_txt:
            m_txt = m_txt.replace(
                'android.permission.INTERNET" />',
                f'android.permission.INTERNET" />\n    <uses-permission android:name="{perm}" />',
                1,
            )
    manifest.write_text(m_txt, encoding="utf-8")

    styles = mobile_dir / "android" / "app" / "src" / "main" / "res" / "values" / "styles.xml"
    if styles.is_file():
        s_txt = styles.read_text(encoding="utf-8")
        edge_items = (
            '        <item name="android:windowTranslucentStatus">false</item>\n'
            '        <item name="android:windowTranslucentNavigation">false</item>\n'
            '        <item name="android:statusBarColor">@android:color/transparent</item>\n'
            '        <item name="android:navigationBarColor">@android:color/transparent</item>\n'
            '        <item name="android:windowBackground">#EBF1FE</item>\n'
        )
        if "android:statusBarColor" not in s_txt and "</style>" in s_txt:
            s_txt = re.sub(
                r'(<style[^>]*AppTheme\.NoActionBar"[^>]*>)',
                rf"\1\n{edge_items}",
                s_txt,
                count=1,
            )
            if "android:statusBarColor" not in s_txt:
                s_txt = s_txt.replace("</style>", f"{edge_items}    </style>", 1)
            styles.write_text(s_txt, encoding="utf-8")

    activity = (
        mobile_dir
        / "android"
        / "app"
        / "src"
        / "main"
        / "java"
        / "ai"
        / "elara"
        / "omni"
        / "MainActivity.java"
    )
    activity.parent.mkdir(parents=True, exist_ok=True)
    activity.write_text(MAIN_ACTIVITY_JAVA, encoding="utf-8")


if __name__ == "__main__":
    patch_android_project(Path(__file__).resolve().parent.parent)
