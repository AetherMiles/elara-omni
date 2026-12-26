"""Patch Capacitor Android project: Full UI Bundle, Edge-to-Edge, In-App APK, Voice & Phone CUA."""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

ACCESSIBILITY_CONFIG_XML = """<?xml version="1.0" encoding="utf-8"?>
<accessibility-service xmlns:android="http://schemas.android.com/apk/res/android"
    android:accessibilityEventTypes="typeWindowStateChanged|typeWindowContentChanged"
    android:accessibilityFeedbackType="feedbackGeneric"
    android:accessibilityFlags="flagRetrieveInteractiveWindows|flagReportViewIds|flagIncludeNotImportantViews"
    android:canPerformGestures="true"
    android:canRetrieveWindowContent="true"
    android:canTakeScreenshot="true"
    android:description="@string/elara_accessibility_desc"
    android:notificationTimeout="120" />
"""

FILE_PATHS_XML = """<?xml version="1.0" encoding="utf-8"?>
<paths xmlns:android="http://schemas.android.com/apk/res/android">
    <external-path name="my_images" path="Pictures" />
    <cache-path name="my_cache_images" path="." />
    <external-files-path name="elara_downloads" path="." />
    <files-path name="elara_files" path="." />
</paths>
"""

PLAN_WIDGET_INFO_XML = """<?xml version="1.0" encoding="utf-8"?>
<appwidget-provider xmlns:android="http://schemas.android.com/apk/res/android"
    android:minWidth="250dp"
    android:minHeight="110dp"
    android:targetCellWidth="4"
    android:targetCellHeight="2"
    android:updatePeriodMillis="1800000"
    android:initialLayout="@layout/elara_plan_widget"
    android:resizeMode="horizontal|vertical"
    android:widgetCategory="home_screen" />
"""

WIDGET_BG_XML = """<?xml version="1.0" encoding="utf-8"?>
<shape xmlns:android="http://schemas.android.com/apk/res/android"
    android:shape="rectangle">
    <gradient
        android:startColor="#F1F6FF"
        android:endColor="#FFFFFF"
        android:angle="270" />
    <corners android:radius="22dp" />
    <stroke android:width="1dp" android:color="#DCE4F6" />
</shape>
"""

WIDGET_BADGE_XML = """<?xml version="1.0" encoding="utf-8"?>
<shape xmlns:android="http://schemas.android.com/apk/res/android"
    android:shape="rectangle">
    <solid android:color="#E5ECFE" />
    <corners android:radius="999dp" />
</shape>
"""

PLAN_WIDGET_LAYOUT_XML = """<?xml version="1.0" encoding="utf-8"?>
<LinearLayout xmlns:android="http://schemas.android.com/apk/res/android"
    android:id="@+id/widget_root"
    android:layout_width="match_parent"
    android:layout_height="match_parent"
    android:orientation="vertical"
    android:background="@drawable/elara_widget_bg"
    android:padding="14dp">

    <LinearLayout
        android:layout_width="match_parent"
        android:layout_height="wrap_content"
        android:orientation="horizontal"
        android:gravity="center_vertical"
        android:layout_marginBottom="8dp">

        <TextView
            android:id="@+id/w_header_title"
            android:layout_width="0dp"
            android:layout_height="wrap_content"
            android:layout_weight="1"
            android:text="✦ 今日与今晚规划"
            android:textColor="#181C26"
            android:textSize="14sp"
            android:textStyle="bold"
            android:maxLines="1"
            android:ellipsize="end" />

        <TextView
            android:id="@+id/w_count_badge"
            android:layout_width="wrap_content"
            android:layout_height="wrap_content"
            android:background="@drawable/elara_widget_badge"
            android:paddingLeft="9dp"
            android:paddingRight="9dp"
            android:paddingTop="2dp"
            android:paddingBottom="2dp"
            android:text="0 项"
            android:textColor="#2E4296"
            android:textSize="11sp"
            android:textStyle="bold" />

        <TextView
            android:id="@+id/w_btn_add"
            android:layout_width="wrap_content"
            android:layout_height="wrap_content"
            android:paddingLeft="8dp"
            android:text="＋"
            android:textColor="#485FC7"
            android:textSize="17sp"
            android:textStyle="bold" />
    </LinearLayout>

    <TextView
        android:id="@+id/w_empty"
        android:layout_width="match_parent"
        android:layout_height="wrap_content"
        android:paddingTop="8dp"
        android:text="今天暂无待办，轻点打开 ELARA 记一条自然语言规划"
        android:textColor="#6B7488"
        android:textSize="12.5sp" />

    <LinearLayout
        android:id="@+id/w_row_0"
        android:layout_width="match_parent"
        android:layout_height="wrap_content"
        android:orientation="horizontal"
        android:gravity="center_vertical"
        android:paddingTop="3dp"
        android:paddingBottom="3dp"
        android:visibility="gone">
        <TextView
            android:id="@+id/w_time_0"
            android:layout_width="wrap_content"
            android:layout_height="wrap_content"
            android:minWidth="42dp"
            android:textColor="#2D7D54"
            android:textSize="12sp"
            android:textStyle="bold" />
        <TextView
            android:id="@+id/w_title_0"
            android:layout_width="0dp"
            android:layout_height="wrap_content"
            android:layout_weight="1"
            android:textColor="#181C26"
            android:textSize="13sp"
            android:maxLines="1"
            android:ellipsize="end" />
    </LinearLayout>

    <LinearLayout
        android:id="@+id/w_row_1"
        android:layout_width="match_parent"
        android:layout_height="wrap_content"
        android:orientation="horizontal"
        android:gravity="center_vertical"
        android:paddingTop="3dp"
        android:paddingBottom="3dp"
        android:visibility="gone">
        <TextView
            android:id="@+id/w_time_1"
            android:layout_width="wrap_content"
            android:layout_height="wrap_content"
            android:minWidth="42dp"
            android:textColor="#2D7D54"
            android:textSize="12sp"
            android:textStyle="bold" />
        <TextView
            android:id="@+id/w_title_1"
            android:layout_width="0dp"
            android:layout_height="wrap_content"
            android:layout_weight="1"
            android:textColor="#181C26"
            android:textSize="13sp"
            android:maxLines="1"
            android:ellipsize="end" />
    </LinearLayout>

    <LinearLayout
        android:id="@+id/w_row_2"
        android:layout_width="match_parent"
        android:layout_height="wrap_content"
        android:orientation="horizontal"
        android:gravity="center_vertical"
        android:paddingTop="3dp"
        android:paddingBottom="3dp"
        android:visibility="gone">
        <TextView
            android:id="@+id/w_time_2"
            android:layout_width="wrap_content"
            android:layout_height="wrap_content"
            android:minWidth="42dp"
            android:textColor="#2D7D54"
            android:textSize="12sp"
            android:textStyle="bold" />
        <TextView
            android:id="@+id/w_title_2"
            android:layout_width="0dp"
            android:layout_height="wrap_content"
            android:layout_weight="1"
            android:textColor="#181C26"
            android:textSize="13sp"
            android:maxLines="1"
            android:ellipsize="end" />
    </LinearLayout>

    <LinearLayout
        android:id="@+id/w_row_3"
        android:layout_width="match_parent"
        android:layout_height="wrap_content"
        android:orientation="horizontal"
        android:gravity="center_vertical"
        android:paddingTop="3dp"
        android:paddingBottom="3dp"
        android:visibility="gone">
        <TextView
            android:id="@+id/w_time_3"
            android:layout_width="wrap_content"
            android:layout_height="wrap_content"
            android:minWidth="42dp"
            android:textColor="#2D7D54"
            android:textSize="12sp"
            android:textStyle="bold" />
        <TextView
            android:id="@+id/w_title_3"
            android:layout_width="0dp"
            android:layout_height="wrap_content"
            android:layout_weight="1"
            android:textColor="#181C26"
            android:textSize="13sp"
            android:maxLines="1"
            android:ellipsize="end" />
    </LinearLayout>

    <LinearLayout
        android:id="@+id/w_row_4"
        android:layout_width="match_parent"
        android:layout_height="wrap_content"
        android:orientation="horizontal"
        android:gravity="center_vertical"
        android:paddingTop="3dp"
        android:paddingBottom="3dp"
        android:visibility="gone">
        <TextView
            android:id="@+id/w_time_4"
            android:layout_width="wrap_content"
            android:layout_height="wrap_content"
            android:minWidth="42dp"
            android:textColor="#2D7D54"
            android:textSize="12sp"
            android:textStyle="bold" />
        <TextView
            android:id="@+id/w_title_4"
            android:layout_width="0dp"
            android:layout_height="wrap_content"
            android:layout_weight="1"
            android:textColor="#181C26"
            android:textSize="13sp"
            android:maxLines="1"
            android:ellipsize="end" />
    </LinearLayout>
</LinearLayout>
"""

PLAN_WIDGET_PROVIDER_JAVA = """package ai.elara.omni;

import android.app.PendingIntent;
import android.appwidget.AppWidgetManager;
import android.appwidget.AppWidgetProvider;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.view.View;
import android.widget.RemoteViews;
import org.json.JSONArray;
import org.json.JSONObject;

public class ElaraPlanWidgetProvider extends AppWidgetProvider {
    private static final String PREFS = "elara_widget_prefs";
    private static final String KEY_TASKS = "tasks_json";
    private static final String KEY_TITLE = "widget_title";

    public static void saveAndRefresh(Context ctx, String tasksJson, String title) {
        SharedPreferences sp = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        sp.edit()
                .putString(KEY_TASKS, tasksJson == null ? "[]" : tasksJson)
                .putString(KEY_TITLE, title == null || title.isEmpty() ? "✦ 今日与今晚规划" : title)
                .apply();
        updateAllWidgets(ctx);
    }

    public static void updateAllWidgets(Context ctx) {
        AppWidgetManager mgr = AppWidgetManager.getInstance(ctx);
        int[] ids = mgr.getAppWidgetIds(
                new ComponentName(ctx, ElaraPlanWidgetProvider.class)
        );
        if (ids != null && ids.length > 0) {
            for (int id : ids) {
                updateOne(ctx, mgr, id);
            }
        }
    }

    @Override
    public void onUpdate(Context context, AppWidgetManager appWidgetManager, int[] appWidgetIds) {
        for (int id : appWidgetIds) {
            updateOne(context, appWidgetManager, id);
        }
    }

    private static void updateOne(Context ctx, AppWidgetManager mgr, int appWidgetId) {
        SharedPreferences sp = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        String raw = sp.getString(KEY_TASKS, "[]");
        String title = sp.getString(KEY_TITLE, "✦ 今日与今晚规划");
        RemoteViews views = new RemoteViews(ctx.getPackageName(), R.layout.elara_plan_widget);
        views.setTextViewText(R.id.w_header_title, title);

        Intent openIntent = new Intent(ctx, MainActivity.class);
        openIntent.putExtra("elara_open_view", "companion");
        openIntent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TOP);
        PendingIntent pi = PendingIntent.getActivity(
                ctx, 1901, openIntent,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE
        );
        views.setOnClickPendingIntent(R.id.widget_root, pi);
        views.setOnClickPendingIntent(R.id.w_btn_add, pi);

        int[] rowIds = {R.id.w_row_0, R.id.w_row_1, R.id.w_row_2, R.id.w_row_3, R.id.w_row_4};
        int[] timeIds = {R.id.w_time_0, R.id.w_time_1, R.id.w_time_2, R.id.w_time_3, R.id.w_time_4};
        int[] titleIds = {
                R.id.w_title_0, R.id.w_title_1, R.id.w_title_2, R.id.w_title_3, R.id.w_title_4
        };
        for (int rid : rowIds) {
            views.setViewVisibility(rid, View.GONE);
        }

        int shown = 0;
        int total = 0;
        try {
            JSONArray arr = new JSONArray(raw);
            total = arr.length();
            for (int i = 0; i < arr.length() && shown < rowIds.length; i++) {
                JSONObject it = arr.optJSONObject(i);
                if (it == null) {
                    continue;
                }
                String tm = it.optString("time", "").trim();
                String txt = it.optString("title", "").trim();
                if (txt.isEmpty()) {
                    continue;
                }
                views.setViewVisibility(rowIds[shown], View.VISIBLE);
                views.setTextViewText(timeIds[shown], tm.isEmpty() ? "○" : tm);
                views.setTextViewText(titleIds[shown], txt);
                shown++;
            }
        } catch (Exception ignored) {
        }

        views.setViewVisibility(R.id.w_empty, shown == 0 ? View.VISIBLE : View.GONE);
        views.setTextViewText(R.id.w_count_badge, total > 0 ? total + " 项待办" : "空闲");
        mgr.updateAppWidget(appWidgetId, views);
    }
}
"""

ACCESSIBILITY_SERVICE_JAVA = """package ai.elara.omni;

import android.accessibilityservice.AccessibilityService;
import android.accessibilityservice.GestureDescription;
import android.graphics.Bitmap;
import android.graphics.Path;
import android.graphics.Rect;
import android.hardware.HardwareBuffer;
import android.os.Build;
import android.os.Bundle;
import android.util.Base64;
import android.util.DisplayMetrics;
import android.view.Display;
import android.view.accessibility.AccessibilityEvent;
import android.view.accessibility.AccessibilityNodeInfo;
import java.io.ByteArrayOutputStream;
import java.util.ArrayDeque;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;
import org.json.JSONArray;
import org.json.JSONObject;

public class ElaraAccessibilityService extends AccessibilityService {
    private static volatile ElaraAccessibilityService instance;
    private static volatile String lastPackage = "";

    public static ElaraAccessibilityService getInstance() {
        return instance;
    }

    public static boolean isRunning() {
        return instance != null;
    }

    public static String getLastPackage() {
        return lastPackage == null ? "" : lastPackage;
    }

    @Override
    protected void onServiceConnected() {
        super.onServiceConnected();
        instance = this;
    }

    @Override
    public void onAccessibilityEvent(AccessibilityEvent event) {
        if (event != null && event.getPackageName() != null) {
            lastPackage = event.getPackageName().toString();
        }
    }

    @Override
    public void onInterrupt() {
        // Keep bound until disabled by user.
    }

    @Override
    public void onDestroy() {
        if (instance == this) {
            instance = null;
        }
        super.onDestroy();
    }

    public JSONObject dumpUiTree(int maxNodes) {
        JSONObject out = new JSONObject();
        JSONArray nodes = new JSONArray();
        DisplayMetrics dm = getResources().getDisplayMetrics();
        try {
            out.put("ok", true);
            out.put("screen_w", dm.widthPixels);
            out.put("screen_h", dm.heightPixels);
            AccessibilityNodeInfo root = getRootInActiveWindow();
            if (root == null) {
                out.put("package", getLastPackage());
                out.put("nodes", nodes);
                return out;
            }
            String pkg = root.getPackageName() != null
                    ? root.getPackageName().toString()
                    : getLastPackage();
            out.put("package", pkg);

            ArrayDeque<AccessibilityNodeInfo> q = new ArrayDeque<>();
            q.add(root);
            int limit = Math.max(20, Math.min(180, maxNodes));
            int idx = 0;
            while (!q.isEmpty() && nodes.length() < limit) {
                AccessibilityNodeInfo n = q.poll();
                if (n == null) {
                    continue;
                }
                int childCount = n.getChildCount();
                for (int i = 0; i < childCount; i++) {
                    AccessibilityNodeInfo c = n.getChild(i);
                    if (c != null) {
                        q.add(c);
                    }
                }
                if (!n.isVisibleToUser()) {
                    continue;
                }
                String txt = n.getText() != null ? n.getText().toString().trim() : "";
                String desc = n.getContentDescription() != null
                        ? n.getContentDescription().toString().trim() : "";
                boolean clickable = n.isClickable();
                boolean editable = n.isEditable();
                boolean scrollable = n.isScrollable();
                if (txt.isEmpty() && desc.isEmpty() && !clickable && !editable && !scrollable) {
                    continue;
                }
                Rect r = new Rect();
                n.getBoundsInScreen(r);
                if (r.width() <= 4 || r.height() <= 4) {
                    continue;
                }
                JSONObject item = new JSONObject();
                item.put("index", ++idx);
                if (!txt.isEmpty()) {
                    item.put("text", txt.length() > 80 ? txt.substring(0, 80) : txt);
                }
                if (!desc.isEmpty()) {
                    item.put("desc", desc.length() > 80 ? desc.substring(0, 80) : desc);
                }
                String cls = n.getClassName() != null ? n.getClassName().toString() : "";
                int dot = cls.lastIndexOf('.');
                item.put("cls", dot >= 0 ? cls.substring(dot + 1) : cls);
                item.put("clickable", clickable);
                item.put("editable", editable);
                item.put("scrollable", scrollable);
                item.put("cx", (r.left + r.right) / 2);
                item.put("cy", (r.top + r.bottom) / 2);
                JSONArray bounds = new JSONArray();
                bounds.put(r.left);
                bounds.put(r.top);
                bounds.put(r.right);
                bounds.put(r.bottom);
                item.put("bounds", bounds);
                nodes.put(item);
            }
            out.put("nodes", nodes);
        } catch (Exception e) {
            try {
                out.put("ok", false);
                out.put("error", e.getMessage());
            } catch (Exception ignored) {
            }
        }
        return out;
    }

    public boolean tap(float x, float y, long durationMs) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.N) {
            return false;
        }
        Path p = new Path();
        p.moveTo(x, y);
        long dur = Math.max(40L, Math.min(2000L, durationMs));
        GestureDescription.StrokeDescription stroke =
                new GestureDescription.StrokeDescription(p, 0L, dur);
        GestureDescription gesture = new GestureDescription.Builder().addStroke(stroke).build();
        return dispatchGesture(gesture, null, null);
    }

    public boolean swipe(float x1, float y1, float x2, float y2, long durationMs) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.N) {
            return false;
        }
        Path p = new Path();
        p.moveTo(x1, y1);
        p.lineTo(x2, y2);
        long dur = Math.max(120L, Math.min(2000L, durationMs));
        GestureDescription.StrokeDescription stroke =
                new GestureDescription.StrokeDescription(p, 0L, dur);
        GestureDescription gesture = new GestureDescription.Builder().addStroke(stroke).build();
        return dispatchGesture(gesture, null, null);
    }

    public boolean inputText(String text) {
        AccessibilityNodeInfo root = getRootInActiveWindow();
        if (root == null) {
            return false;
        }
        AccessibilityNodeInfo target = root.findFocus(AccessibilityNodeInfo.FOCUS_INPUT);
        if (target == null || !target.isEditable()) {
            target = findFirstEditable(root);
        }
        if (target == null) {
            return false;
        }
        target.performAction(AccessibilityNodeInfo.ACTION_FOCUS);
        Bundle args = new Bundle();
        args.putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, text);
        return target.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, args);
    }

    private AccessibilityNodeInfo findFirstEditable(AccessibilityNodeInfo root) {
        ArrayDeque<AccessibilityNodeInfo> q = new ArrayDeque<>();
        q.add(root);
        while (!q.isEmpty()) {
            AccessibilityNodeInfo n = q.poll();
            if (n == null) {
                continue;
            }
            if (n.isEditable() && n.isVisibleToUser()) {
                return n;
            }
            int c = n.getChildCount();
            for (int i = 0; i < c; i++) {
                AccessibilityNodeInfo ch = n.getChild(i);
                if (ch != null) {
                    q.add(ch);
                }
            }
        }
        return null;
    }

    public boolean performKey(String key) {
        if (key == null) {
            return false;
        }
        switch (key.toLowerCase()) {
            case "back":
                return performGlobalAction(GLOBAL_ACTION_BACK);
            case "home":
                return performGlobalAction(GLOBAL_ACTION_HOME);
            case "recents":
                return performGlobalAction(GLOBAL_ACTION_RECENTS);
            case "notifications":
                return performGlobalAction(GLOBAL_ACTION_NOTIFICATIONS);
            case "quick_settings":
                return performGlobalAction(GLOBAL_ACTION_QUICK_SETTINGS);
            default:
                return false;
        }
    }

    public String captureScreenshotBase64() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.R) {
            return "";
        }
        CountDownLatch latch = new CountDownLatch(1);
        AtomicReference<String> ref = new AtomicReference<>("");
        try {
            takeScreenshot(
                    Display.DEFAULT_DISPLAY,
                    getMainExecutor(),
                    new TakeScreenshotCallback() {
                        @Override
                        public void onSuccess(ScreenshotResult result) {
                            HardwareBuffer hb = result.getHardwareBuffer();
                            try {
                                Bitmap hw = Bitmap.wrapHardwareBuffer(hb, result.getColorSpace());
                                if (hw != null) {
                                    Bitmap soft = hw.copy(Bitmap.Config.ARGB_8888, false);
                                    hw.recycle();
                                    if (soft != null) {
                                        int w = soft.getWidth();
                                        int h = soft.getHeight();
                                        Bitmap scaled = soft;
                                        if (w > 720) {
                                            int nw = 720;
                                            int nh = Math.max(1, Math.round(h * (720f / w)));
                                            scaled = Bitmap.createScaledBitmap(soft, nw, nh, true);
                                        }
                                        ByteArrayOutputStream bos = new ByteArrayOutputStream();
                                        scaled.compress(Bitmap.CompressFormat.JPEG, 72, bos);
                                        if (scaled != soft) {
                                            scaled.recycle();
                                        }
                                        soft.recycle();
                                        byte[] jpg = bos.toByteArray();
                                        ref.set(Base64.encodeToString(jpg, Base64.NO_WRAP));
                                    }
                                }
                            } catch (Exception ignored) {
                            } finally {
                                if (hb != null) {
                                    hb.close();
                                }
                                latch.countDown();
                            }
                        }

                        @Override
                        public void onFailure(int errorCode) {
                            latch.countDown();
                        }
                    }
            );
            latch.await(4500L, TimeUnit.MILLISECONDS);
        } catch (Exception ignored) {
        }
        return ref.get();
    }
}
"""

MAIN_ACTIVITY_JAVA = """package ai.elara.omni;

import android.Manifest;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.appwidget.AppWidgetManager;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.PackageManager;
import android.content.pm.ResolveInfo;
import android.content.pm.ServiceInfo;
import android.graphics.Color;
import android.media.AudioFormat;
import android.media.AudioManager;
import android.media.AudioRecord;
import android.media.MediaRecorder;
import android.net.Uri;
import android.os.BatteryManager;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.os.StatFs;
import android.os.SystemClock;
import android.provider.AlarmClock;
import android.provider.Settings;
import android.speech.RecognitionListener;
import android.speech.RecognitionService;
import android.speech.RecognizerIntent;
import android.speech.SpeechRecognizer;
import android.speech.tts.TextToSpeech;
import android.util.Base64;
import android.util.DisplayMetrics;
import android.view.KeyEvent;
import android.view.View;
import android.view.Window;
import android.view.WindowManager;
import android.webkit.JavascriptInterface;
import android.webkit.MimeTypeMap;
import android.webkit.WebView;
import androidx.core.app.ActivityCompat;
import androidx.core.app.NotificationCompat;
import androidx.core.content.ContextCompat;
import androidx.core.content.FileProvider;
import androidx.core.graphics.Insets;
import androidx.core.view.ViewCompat;
import androidx.core.view.WindowCompat;
import androidx.core.view.WindowInsetsCompat;
import androidx.core.view.WindowInsetsControllerCompat;
import com.getcapacitor.BridgeActivity;
import java.io.BufferedReader;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.HttpURLConnection;
import java.net.InetAddress;
import java.net.InterfaceAddress;
import java.net.NetworkInterface;
import java.net.ServerSocket;
import java.net.Socket;
import java.net.URL;
import java.net.URLDecoder;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Enumeration;
import java.util.HashSet;
import java.util.Iterator;
import java.util.List;
import java.util.Locale;
import java.util.Set;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import org.json.JSONArray;
import org.json.JSONObject;

public class MainActivity extends BridgeActivity {
    private static final int REQ_CAMERA = 1001;
    private static final int REQ_AUDIO = 1002;
    private static final int REQ_SPEECH = 1003;
    private static final int DISCOVERY_PORT = 8769;
    private static final String NOTIF_CHANNEL_ID = "elara_omni_alerts";

    private final ExecutorService bgPool = Executors.newCachedThreadPool();
    private volatile int insetTopDp = 0;
    private volatile int insetBottomDp = 0;
    private volatile boolean darkTheme = false;
    private volatile boolean immersiveHidden = false;
    private volatile File pendingInstallApk = null;

    private TextToSpeech ttsEngine = null;
    private volatile boolean ttsReady = false;
    private SpeechRecognizer speechRecognizer = null;
    private volatile long lastRmsPushMs = 0L;
    private volatile ServerSocket oauthServer = null;
    private volatile String pendingOpenView = "";

    private final Object recLock = new Object();
    private volatile boolean recordingWav = false;
    private AudioRecord audioRecord = null;
    private ByteArrayOutputStream pcmBuffer = null;
    private Thread recThread = null;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        captureLaunchView(getIntent());
        configureEdgeToEdge();
        setupInsetsAndBridges();
        initNativeTts();
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        captureLaunchView(intent);
        if (pendingOpenView != null && !pendingOpenView.isEmpty()) {
            String target = pendingOpenView;
            pendingOpenView = "";
            evalJs("if(window.__elaraOpenView)window.__elaraOpenView("
                    + JSONObject.quote(target) + ");");
        }
    }

    private void captureLaunchView(Intent intent) {
        if (intent != null) {
            String v = intent.getStringExtra("elara_open_view");
            if (v != null && !v.trim().isEmpty()) {
                pendingOpenView = v.trim();
            }
        }
    }

    @Override
    public void onResume() {
        super.onResume();
        applySystemBarAppearance();
        pushInsetsToWeb();
        File pending = pendingInstallApk;
        if (pending != null && pending.isFile()) {
            if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O
                    || getPackageManager().canRequestPackageInstalls()) {
                pendingInstallApk = null;
                launchApkInstaller(pending);
            }
        }
    }

    @Override
    public void onDestroy() {
        stopWavRecordingInternal();
        destroySpeechRecognizer();
        closeOauthServer();
        bgPool.shutdownNow();
        if (ttsEngine != null) {
            try {
                ttsEngine.stop();
                ttsEngine.shutdown();
            } catch (Exception ignored) {
            }
            ttsEngine = null;
        }
        super.onDestroy();
    }

    private void closeOauthServer() {
        ServerSocket srv = oauthServer;
        oauthServer = null;
        if (srv != null) {
            try {
                srv.close();
            } catch (Exception ignored) {
            }
        }
    }

    private void destroySpeechRecognizer() {
        runOnUiThread(() -> {
            if (speechRecognizer != null) {
                try {
                    speechRecognizer.cancel();
                    speechRecognizer.destroy();
                } catch (Exception ignored) {
                }
                speechRecognizer = null;
            }
        });
    }

    private void initNativeTts() {
        try {
            ttsEngine = new TextToSpeech(this, status -> {
                if (status == TextToSpeech.SUCCESS && ttsEngine != null) {
                    ttsEngine.setLanguage(Locale.SIMPLIFIED_CHINESE);
                    ttsReady = true;
                }
            });
        } catch (Exception ignored) {
        }
    }

    private void evalJs(final String script) {
        if (this.bridge == null || this.bridge.getWebView() == null) {
            return;
        }
        final WebView wv = this.bridge.getWebView();
        wv.post(() -> wv.evaluateJavascript(script, null));
    }

    @Override
    public void onRequestPermissionsResult(
            int requestCode, String[] permissions, int[] grantResults
    ) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        boolean granted = grantResults.length > 0
                && grantResults[0] == PackageManager.PERMISSION_GRANTED;
        if (requestCode == REQ_CAMERA) {
            evalJs("if(window.__elaraCameraPermResult)window.__elaraCameraPermResult("
                    + granted + ");");
        } else if (requestCode == REQ_AUDIO) {
            evalJs("if(window.__elaraAudioPermResult)window.__elaraAudioPermResult("
                    + granted + ");");
        }
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode == REQ_SPEECH) {
            String spoken = "";
            if (resultCode == RESULT_OK && data != null) {
                ArrayList<String> list = data.getStringArrayListExtra(
                        RecognizerIntent.EXTRA_RESULTS
                );
                if (list != null && !list.isEmpty() && list.get(0) != null) {
                    spoken = list.get(0).trim();
                }
            }
            String q = JSONObject.quote(spoken);
            evalJs("if(window.__elaraVoiceResult)window.__elaraVoiceResult(" + q + ");");
        }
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

    private void setupInsetsAndBridges() {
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
            wv.getSettings().setMediaPlaybackRequiresUserGesture(false);
            wv.addJavascriptInterface(new SystemBarsBridge(), "ElaraSystemBars");
            wv.addJavascriptInterface(new PhoneControlBridge(), "ElaraPhone");
            wv.addJavascriptInterface(new NativeVoiceBridge(), "ElaraVoice");
            wv.addJavascriptInterface(new NativeNetBridge(), "ElaraNet");
            wv.addJavascriptInterface(new NativeFilesBridge(), "ElaraFiles");
            wv.addJavascriptInterface(new DeviceControlBridge(), "ElaraDevice");
            wv.addJavascriptInterface(new NativeAuthBridge(), "ElaraAuth");
            wv.addJavascriptInterface(new WidgetBridge(), "ElaraWidget");
            wv.setDownloadListener((url, ua, cd, mime, len) -> {
                if (url == null || url.isEmpty()) {
                    return;
                }
                boolean isApk = url.toLowerCase(Locale.ROOT).contains(".apk")
                        || (mime != null && mime.contains("android.package"));
                if (isApk) {
                    downloadAndInstallApk(url);
                } else {
                    openExternalUrl(url);
                }
            });
        }
    }

    private void pushInsetsToWeb() {
        final int top = insetTopDp;
        final int bottom = insetBottomDp;
        String js = "try{"
                + "document.documentElement.style.setProperty('--native-inset-top','"
                + top + "px');"
                + "document.documentElement.style.setProperty('--native-inset-bottom','"
                + bottom + "px');"
                + "if(window.__elaraApplyInsets)window.__elaraApplyInsets("
                + top + "," + bottom + ");"
                + "}catch(e){}";
        evalJs(js);
    }

    private void pushApkProgress(int pct, String msg) {
        evalJs("if(window.__elaraApkProgress)window.__elaraApkProgress("
                + pct + "," + JSONObject.quote(msg) + ");");
    }

    private void openExternalUrl(final String url) {
        runOnUiThread(() -> {
            try {
                Intent i = new Intent(Intent.ACTION_VIEW, Uri.parse(url));
                i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                startActivity(i);
            } catch (Exception ignored) {
            }
        });
    }

    private void launchApkInstaller(final File apkFile) {
        runOnUiThread(() -> {
            try {
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O
                        && !getPackageManager().canRequestPackageInstalls()) {
                    pendingInstallApk = apkFile;
                    pushApkProgress(100, "请在系统设置中允许安装此应用，返回后将自动继续安装");
                    Intent perm = new Intent(
                            Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                            Uri.parse("package:" + getPackageName())
                    );
                    perm.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                    startActivity(perm);
                    return;
                }
                Uri uri = FileProvider.getUriForFile(
                        MainActivity.this,
                        getPackageName() + ".fileprovider",
                        apkFile
                );
                Intent install = new Intent(Intent.ACTION_VIEW);
                install.setDataAndType(uri, "application/vnd.android.package-archive");
                install.addFlags(
                        Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_ACTIVITY_NEW_TASK
                );
                startActivity(install);
                pushApkProgress(100, "已调起系统安装器");
            } catch (Exception e) {
                pushApkProgress(-1, "调起安装器失败：" + e.getMessage());
            }
        });
    }

    private void downloadAndInstallApk(final String rawUrl) {
        new Thread(() -> {
            pushApkProgress(1, "正在连接安装包下载地址…");
            HttpURLConnection conn = null;
            File tmp = new File(getCacheDir(), "elara_update.apk.part");
            File dest = new File(getCacheDir(), "elara_update.apk");
            try {
                String current = rawUrl;
                for (int hop = 0; hop < 6; hop++) {
                    conn = (HttpURLConnection) new URL(current).openConnection();
                    conn.setConnectTimeout(15000);
                    conn.setReadTimeout(45000);
                    conn.setInstanceFollowRedirects(false);
                    conn.setRequestProperty("User-Agent", "ELARA-Omni-Android/0.15");
                    int code = conn.getResponseCode();
                    if (code == 301 || code == 302 || code == 303 || code == 307 || code == 308) {
                        String loc = conn.getHeaderField("Location");
                        conn.disconnect();
                        if (loc == null || loc.isEmpty()) {
                            throw new RuntimeException("重定向地址为空");
                        }
                        current = new URL(new URL(current), loc).toString();
                        continue;
                    }
                    if (code < 200 || code >= 300) {
                        throw new RuntimeException("HTTP " + code);
                    }
                    break;
                }
                if (conn == null) {
                    throw new RuntimeException("无法建立下载连接");
                }
                long total = conn.getContentLengthLong();
                long done = 0L;
                long lastEmit = 0L;
                try (InputStream in = conn.getInputStream();
                     FileOutputStream out = new FileOutputStream(tmp)) {
                    byte[] buf = new byte[32768];
                    int n;
                    while ((n = in.read(buf)) > 0) {
                        out.write(buf, 0, n);
                        done += n;
                        long now = System.currentTimeMillis();
                        if (now - lastEmit > 140L) {
                            lastEmit = now;
                            int pct = total > 0
                                    ? Math.min(99, (int) ((done * 100L) / total))
                                    : 50;
                            String mb = String.format(Locale.US, "%.1f MB", done / 1048576.0);
                            pushApkProgress(pct, "正在下载安装包 " + pct + "% (" + mb + ")…");
                        }
                    }
                }
                if (done < 50000L) {
                    throw new RuntimeException("安装包不完整，请重试");
                }
                if (dest.exists()) {
                    dest.delete();
                }
                if (!tmp.renameTo(dest)) {
                    throw new RuntimeException("保存安装包失败");
                }
                pushApkProgress(100, "下载完成，正在调起安装…");
                launchApkInstaller(dest);
            } catch (Exception e) {
                tmp.delete();
                pushApkProgress(-1, "下载失败：" + e.getMessage() + "，正在改用系统浏览器打开…");
                openExternalUrl(rawUrl);
            } finally {
                if (conn != null) {
                    conn.disconnect();
                }
            }
        }).start();
    }

    private byte[] wrapPcmToWav(byte[] pcm, int sampleRate) {
        int totalDataLen = pcm.length + 36;
        int byteRate = sampleRate * 2;
        byte[] header = new byte[44];
        header[0] = 'R'; header[1] = 'I'; header[2] = 'F'; header[3] = 'F';
        header[4] = (byte) (totalDataLen & 0xff);
        header[5] = (byte) ((totalDataLen >> 8) & 0xff);
        header[6] = (byte) ((totalDataLen >> 16) & 0xff);
        header[7] = (byte) ((totalDataLen >> 24) & 0xff);
        header[8] = 'W'; header[9] = 'A'; header[10] = 'V'; header[11] = 'E';
        header[12] = 'f'; header[13] = 'm'; header[14] = 't'; header[15] = ' ';
        header[16] = 16; header[17] = 0; header[18] = 0; header[19] = 0;
        header[20] = 1; header[21] = 0;
        header[22] = 1; header[23] = 0;
        header[24] = (byte) (sampleRate & 0xff);
        header[25] = (byte) ((sampleRate >> 8) & 0xff);
        header[26] = (byte) ((sampleRate >> 16) & 0xff);
        header[27] = (byte) ((sampleRate >> 24) & 0xff);
        header[28] = (byte) (byteRate & 0xff);
        header[29] = (byte) ((byteRate >> 8) & 0xff);
        header[30] = (byte) ((byteRate >> 16) & 0xff);
        header[31] = (byte) ((byteRate >> 24) & 0xff);
        header[32] = 2; header[33] = 0;
        header[34] = 16; header[35] = 0;
        header[36] = 'd'; header[37] = 'a'; header[38] = 't'; header[39] = 'a';
        header[40] = (byte) (pcm.length & 0xff);
        header[41] = (byte) ((pcm.length >> 8) & 0xff);
        header[42] = (byte) ((pcm.length >> 16) & 0xff);
        header[43] = (byte) ((pcm.length >> 24) & 0xff);
        byte[] wav = new byte[44 + pcm.length];
        System.arraycopy(header, 0, wav, 0, 44);
        System.arraycopy(pcm, 0, wav, 44, pcm.length);
        return wav;
    }

    private String stopWavRecordingInternal() {
        byte[] pcm = new byte[0];
        synchronized (recLock) {
            recordingWav = false;
            if (audioRecord != null) {
                try {
                    audioRecord.stop();
                } catch (Exception ignored) {
                }
                try {
                    audioRecord.release();
                } catch (Exception ignored) {
                }
                audioRecord = null;
            }
            if (recThread != null) {
                try {
                    recThread.join(600L);
                } catch (Exception ignored) {
                }
                recThread = null;
            }
            if (pcmBuffer != null) {
                pcm = pcmBuffer.toByteArray();
                pcmBuffer = null;
            }
        }
        if (pcm.length < 1600) {
            return "";
        }
        return Base64.encodeToString(wrapPcmToWav(pcm, 16000), Base64.NO_WRAP);
    }

    private File getWorkspaceRoot() {
        File base = getExternalFilesDir(null);
        if (base == null) {
            base = getFilesDir();
        }
        File ws = new File(base, "workspace");
        if (!ws.exists()) {
            ws.mkdirs();
        }
        return ws;
    }

    private File resolveSafeWorkspaceFile(String relPath) throws Exception {
        File root = getWorkspaceRoot().getCanonicalFile();
        String clean = relPath == null ? "" : relPath.replace("\\\\", "/").trim();
        while (clean.startsWith("/")) {
            clean = clean.substring(1);
        }
        File target = clean.isEmpty() ? root : new File(root, clean).getCanonicalFile();
        String rPath = root.getPath();
        String tPath = target.getPath();
        if (!tPath.equals(rPath) && !tPath.startsWith(rPath + File.separator)) {
            throw new SecurityException("禁止访问工作区外路径");
        }
        return target;
    }

    private final class NativeNetBridge {
        @JavascriptInterface
        public void httpGetAsync(
                final String reqId, final String rawUrl, final String headersJson
        ) {
            bgPool.execute(() -> {
                String out = httpGetJson(rawUrl, headersJson);
                evalJs("if(window.__elaraNetCb)window.__elaraNetCb("
                        + JSONObject.quote(reqId) + ","
                        + JSONObject.quote(out) + ");");
            });
        }

        @JavascriptInterface
        public void httpPostAsync(
                final String reqId,
                final String rawUrl,
                final String headersJson,
                final String bodyText
        ) {
            bgPool.execute(() -> {
                String out = httpPostJson(rawUrl, headersJson, bodyText);
                evalJs("if(window.__elaraNetCb)window.__elaraNetCb("
                        + JSONObject.quote(reqId) + ","
                        + JSONObject.quote(out) + ");");
            });
        }

        @JavascriptInterface
        public String httpGetJson(String rawUrl, String headersJson) {
            JSONObject res = new JSONObject();
            HttpURLConnection conn = null;
            try {
                String current = rawUrl == null ? "" : rawUrl.trim();
                JSONObject hdrs = (headersJson != null && !headersJson.isEmpty())
                        ? new JSONObject(headersJson) : new JSONObject();
                int code = 0;
                for (int hop = 0; hop < 6; hop++) {
                    conn = (HttpURLConnection) new URL(current).openConnection();
                    conn.setConnectTimeout(12000);
                    conn.setReadTimeout(20000);
                    conn.setInstanceFollowRedirects(false);
                    conn.setRequestProperty("User-Agent", "ELARA-Omni-Android/0.16");
                    Iterator<String> keys = hdrs.keys();
                    while (keys.hasNext()) {
                        String k = keys.next();
                        conn.setRequestProperty(k, hdrs.optString(k, ""));
                    }
                    code = conn.getResponseCode();
                    if (code == 301 || code == 302 || code == 303 || code == 307 || code == 308) {
                        String loc = conn.getHeaderField("Location");
                        conn.disconnect();
                        if (loc == null || loc.isEmpty()) {
                            break;
                        }
                        current = new URL(new URL(current), loc).toString();
                        continue;
                    }
                    break;
                }
                if (conn == null) {
                    res.put("ok", false);
                    res.put("error", "无法连接");
                    return res.toString();
                }
                InputStream in = (code >= 200 && code < 400)
                        ? conn.getInputStream() : conn.getErrorStream();
                ByteArrayOutputStream bos = new ByteArrayOutputStream();
                if (in != null) {
                    byte[] buf = new byte[16384];
                    int n;
                    while ((n = in.read(buf)) > 0 && bos.size() < 512 * 1024) {
                        bos.write(buf, 0, n);
                    }
                    in.close();
                }
                res.put("ok", code >= 200 && code < 300);
                res.put("status", code);
                res.put("body", new String(bos.toByteArray(), StandardCharsets.UTF_8));
            } catch (Exception e) {
                try {
                    res.put("ok", false);
                    res.put("status", 0);
                    res.put("error", e.getMessage());
                } catch (Exception ignored) {
                }
            } finally {
                if (conn != null) {
                    conn.disconnect();
                }
            }
            return res.toString();
        }

        @JavascriptInterface
        public String httpPostJson(String rawUrl, String headersJson, String bodyText) {
            JSONObject res = new JSONObject();
            HttpURLConnection conn = null;
            try {
                conn = (HttpURLConnection) new URL(rawUrl.trim()).openConnection();
                conn.setRequestMethod("POST");
                conn.setConnectTimeout(15000);
                conn.setReadTimeout(45000);
                conn.setDoOutput(true);
                conn.setRequestProperty("Content-Type", "application/json; charset=utf-8");
                conn.setRequestProperty("User-Agent", "ELARA-Omni-Android/0.16");
                if (headersJson != null && !headersJson.isEmpty()) {
                    JSONObject hdrs = new JSONObject(headersJson);
                    Iterator<String> keys = hdrs.keys();
                    while (keys.hasNext()) {
                        String k = keys.next();
                        conn.setRequestProperty(k, hdrs.optString(k, ""));
                    }
                }
                byte[] outBytes = (bodyText == null ? "" : bodyText)
                        .getBytes(StandardCharsets.UTF_8);
                try (OutputStream os = conn.getOutputStream()) {
                    os.write(outBytes);
                }
                int code = conn.getResponseCode();
                InputStream in = (code >= 200 && code < 400)
                        ? conn.getInputStream() : conn.getErrorStream();
                ByteArrayOutputStream bos = new ByteArrayOutputStream();
                if (in != null) {
                    byte[] buf = new byte[16384];
                    int n;
                    while ((n = in.read(buf)) > 0 && bos.size() < 1024 * 1024) {
                        bos.write(buf, 0, n);
                    }
                    in.close();
                }
                res.put("ok", code >= 200 && code < 300);
                res.put("status", code);
                res.put("body", new String(bos.toByteArray(), StandardCharsets.UTF_8));
            } catch (Exception e) {
                try {
                    res.put("ok", false);
                    res.put("status", 0);
                    res.put("error", e.getMessage());
                } catch (Exception ignored) {
                }
            } finally {
                if (conn != null) {
                    conn.disconnect();
                }
            }
            return res.toString();
        }
    }

    private final class NativeFilesBridge {
        @JavascriptInterface
        public String listDirJson(String relPath) {
            JSONObject res = new JSONObject();
            try {
                File dir = resolveSafeWorkspaceFile(relPath);
                File root = getWorkspaceRoot().getCanonicalFile();
                if (dir.isFile()) {
                    res.put("ok", true);
                    res.put("kind", "file");
                    res.put("path", relPath);
                    res.put("content", readSmallText(dir));
                    return res.toString();
                }
                File[] children = dir.listFiles();
                JSONArray arr = new JSONArray();
                if (children != null) {
                    Arrays.sort(children, (a, b) -> {
                        if (a.isDirectory() != b.isDirectory()) {
                            return a.isDirectory() ? -1 : 1;
                        }
                        return a.getName().compareToIgnoreCase(b.getName());
                    });
                    for (File f : children) {
                        JSONObject item = new JSONObject();
                        String rel = f.getCanonicalPath().substring(root.getPath().length());
                        while (rel.startsWith(File.separator)) {
                            rel = rel.substring(1);
                        }
                        item.put("name", f.getName());
                        item.put("path", rel.replace("\\\\", "/"));
                        item.put("is_dir", f.isDirectory());
                        item.put("size", f.isDirectory() ? 0 : f.length());
                        arr.put(item);
                    }
                }
                String curRel = dir.getPath().substring(root.getPath().length());
                while (curRel.startsWith(File.separator)) {
                    curRel = curRel.substring(1);
                }
                int slash = curRel.lastIndexOf(File.separatorChar);
                String parentRel = slash > 0 ? curRel.substring(0, slash) : "";
                res.put("ok", true);
                res.put("kind", "dir");
                res.put("path", curRel.isEmpty() ? "Android 沙箱工作区" : curRel);
                res.put("parent", parentRel);
                res.put("entries", arr);
            } catch (Exception e) {
                try {
                    res.put("ok", false);
                    res.put("error", e.getMessage());
                } catch (Exception ignored) {
                }
            }
            return res.toString();
        }

        private String readSmallText(File f) throws Exception {
            ByteArrayOutputStream bos = new ByteArrayOutputStream();
            try (FileInputStream fis = new FileInputStream(f)) {
                byte[] buf = new byte[8192];
                int n;
                while ((n = fis.read(buf)) > 0 && bos.size() < 65536) {
                    bos.write(buf, 0, n);
                }
            }
            return new String(bos.toByteArray(), StandardCharsets.UTF_8);
        }

        @JavascriptInterface
        public String writeFileJson(String relPath, String content) {
            JSONObject res = new JSONObject();
            try {
                File f = resolveSafeWorkspaceFile(relPath);
                if (f.getParentFile() != null) {
                    f.getParentFile().mkdirs();
                }
                try (FileOutputStream fos = new FileOutputStream(f)) {
                    fos.write((content == null ? "" : content).getBytes(StandardCharsets.UTF_8));
                }
                res.put("ok", true);
                res.put("path", relPath);
                res.put("size", f.length());
            } catch (Exception e) {
                try {
                    res.put("ok", false);
                    res.put("error", e.getMessage());
                } catch (Exception ignored) {
                }
            }
            return res.toString();
        }

        @JavascriptInterface
        public String deleteFileJson(String relPath) {
            JSONObject res = new JSONObject();
            try {
                File f = resolveSafeWorkspaceFile(relPath);
                boolean ok = f.isFile() && f.delete();
                res.put("ok", ok);
            } catch (Exception e) {
                try {
                    res.put("ok", false);
                    res.put("error", e.getMessage());
                } catch (Exception ignored) {
                }
            }
            return res.toString();
        }

        @JavascriptInterface
        public void downloadToPhone(
                final String rawUrl, final String filename, final String token
        ) {
            new Thread(() -> {
                HttpURLConnection conn = null;
                try {
                    File dlDir = getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS);
                    if (dlDir == null) {
                        dlDir = getWorkspaceRoot();
                    }
                    dlDir.mkdirs();
                    String safe = (filename == null ? "file.bin" : filename)
                            .replaceAll("[/\\\\\\\\:*?\\"<>|]", "_");
                    if (safe.isEmpty()) {
                        safe = "elara_file.bin";
                    }
                    File dest = new File(dlDir, safe);
                    conn = (HttpURLConnection) new URL(rawUrl.trim()).openConnection();
                    conn.setConnectTimeout(15000);
                    conn.setReadTimeout(60000);
                    if (token != null && !token.isEmpty()) {
                        conn.setRequestProperty("X-Elara-Token", token);
                    }
                    int code = conn.getResponseCode();
                    if (code < 200 || code >= 300) {
                        throw new RuntimeException("HTTP " + code);
                    }
                    try (InputStream in = conn.getInputStream();
                         FileOutputStream out = new FileOutputStream(dest)) {
                        byte[] buf = new byte[32768];
                        int n;
                        while ((n = in.read(buf)) > 0) {
                            out.write(buf, 0, n);
                        }
                    }
                    evalJs("if(window.__elaraTransferDone)window.__elaraTransferDone(true,"
                            + JSONObject.quote(dest.getName()) + ","
                            + JSONObject.quote(dest.getAbsolutePath()) + ");");
                    openDownloadedFile(dest);
                } catch (Exception e) {
                    evalJs("if(window.__elaraTransferDone)window.__elaraTransferDone(false,"
                            + JSONObject.quote(String.valueOf(e.getMessage())) + ",'');");
                } finally {
                    if (conn != null) {
                        conn.disconnect();
                    }
                }
            }).start();
        }

        private void openDownloadedFile(final File file) {
            runOnUiThread(() -> {
                try {
                    String name = file.getName().toLowerCase(Locale.ROOT);
                    if (name.endsWith(".apk")) {
                        launchApkInstaller(file);
                        return;
                    }
                    int dot = name.lastIndexOf('.');
                    String ext = dot >= 0 ? name.substring(dot + 1) : "";
                    String mime = MimeTypeMap.getSingleton().getMimeTypeFromExtension(ext);
                    if (mime == null || mime.isEmpty()) {
                        mime = "*/*";
                    }
                    Uri uri = FileProvider.getUriForFile(
                            MainActivity.this,
                            getPackageName() + ".fileprovider",
                            file
                    );
                    Intent view = new Intent(Intent.ACTION_VIEW);
                    view.setDataAndType(uri, mime);
                    view.addFlags(
                            Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_ACTIVITY_NEW_TASK
                    );
                    startActivity(Intent.createChooser(view, "打开已接收的文件"));
                } catch (Exception ignored) {
                }
            });
        }
    }

    private final class NativeVoiceBridge {
        @JavascriptInterface
        public boolean hasAudioPermission() {
            return ContextCompat.checkSelfPermission(
                    MainActivity.this, Manifest.permission.RECORD_AUDIO
            ) == PackageManager.PERMISSION_GRANTED;
        }

        @JavascriptInterface
        public boolean requestAudioPermission() {
            boolean ok = hasAudioPermission();
            if (!ok) {
                runOnUiThread(() -> ActivityCompat.requestPermissions(
                        MainActivity.this,
                        new String[]{Manifest.permission.RECORD_AUDIO},
                        REQ_AUDIO
                ));
            }
            return ok;
        }

        @JavascriptInterface
        public boolean hasSystemSpeechRecognizer() {
            Intent i = new Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH);
            return i.resolveActivity(getPackageManager()) != null;
        }

        private ComponentName findRecognitionService() {
            try {
                Intent svcIntent = new Intent(RecognitionService.SERVICE_INTERFACE);
                List<ResolveInfo> list = getPackageManager().queryIntentServices(svcIntent, 0);
                if (list != null && !list.isEmpty()) {
                    ServiceInfo si = list.get(0).serviceInfo;
                    if (si != null) {
                        return new ComponentName(si.packageName, si.name);
                    }
                }
            } catch (Exception ignored) {
            }
            return null;
        }

        @JavascriptInterface
        public boolean hasHeadlessSpeech() {
            try {
                return SpeechRecognizer.isRecognitionAvailable(MainActivity.this)
                        || findRecognitionService() != null;
            } catch (Exception e) {
                return false;
            }
        }

        @JavascriptInterface
        public boolean startHeadlessSpeech() {
            if (!hasAudioPermission()) {
                requestAudioPermission();
                return false;
            }
            if (!hasHeadlessSpeech()) {
                return false;
            }
            runOnUiThread(() -> {
                try {
                    if (speechRecognizer != null) {
                        try {
                            speechRecognizer.cancel();
                            speechRecognizer.destroy();
                        } catch (Exception ignored) {
                        }
                    }
                    if (SpeechRecognizer.isRecognitionAvailable(MainActivity.this)) {
                        speechRecognizer = SpeechRecognizer.createSpeechRecognizer(
                                MainActivity.this
                        );
                    } else {
                        ComponentName cn = findRecognitionService();
                        speechRecognizer = cn != null
                                ? SpeechRecognizer.createSpeechRecognizer(MainActivity.this, cn)
                                : null;
                    }
                    if (speechRecognizer == null) {
                        evalJs("if(window.__elaraVoiceError)window.__elaraVoiceError(-1);");
                        return;
                    }
                    speechRecognizer.setRecognitionListener(new RecognitionListener() {
                        @Override
                        public void onReadyForSpeech(Bundle params) {
                            evalJs("if(window.__elaraVoiceReady)window.__elaraVoiceReady();");
                        }

                        @Override
                        public void onBeginningOfSpeech() {
                        }

                        @Override
                        public void onRmsChanged(float rmsdB) {
                            long now = System.currentTimeMillis();
                            if (now - lastRmsPushMs < 45L) {
                                return;
                            }
                            lastRmsPushMs = now;
                            int lvl = Math.max(0, Math.min(100, Math.round((rmsdB + 2f) * 8.5f)));
                            evalJs("if(window.__elaraVoiceRms)"
                                    + "window.__elaraVoiceRms(" + lvl + ");");
                        }

                        @Override
                        public void onBufferReceived(byte[] buffer) {
                        }

                        @Override
                        public void onEndOfSpeech() {
                        }

                        @Override
                        public void onError(int error) {
                            evalJs("if(window.__elaraVoiceError)window.__elaraVoiceError("
                                    + error + ");");
                        }

                        @Override
                        public void onResults(Bundle results) {
                            String txt = "";
                            if (results != null) {
                                ArrayList<String> list = results.getStringArrayList(
                                        SpeechRecognizer.RESULTS_RECOGNITION
                                );
                                if (list != null && !list.isEmpty() && list.get(0) != null) {
                                    txt = list.get(0).trim();
                                }
                            }
                            evalJs("if(window.__elaraVoiceFinal)window.__elaraVoiceFinal("
                                    + JSONObject.quote(txt) + ");");
                        }

                        @Override
                        public void onPartialResults(Bundle partialResults) {
                            if (partialResults == null) {
                                return;
                            }
                            ArrayList<String> list = partialResults.getStringArrayList(
                                    SpeechRecognizer.RESULTS_RECOGNITION
                            );
                            if (list != null && !list.isEmpty() && list.get(0) != null) {
                                String part = list.get(0).trim();
                                if (!part.isEmpty()) {
                                    evalJs("if(window.__elaraVoicePartial)"
                                            + "window.__elaraVoicePartial("
                                            + JSONObject.quote(part) + ");");
                                }
                            }
                        }

                        @Override
                        public void onEvent(int eventType, Bundle params) {
                        }
                    });
                    Intent intent = new Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH);
                    intent.putExtra(
                            RecognizerIntent.EXTRA_LANGUAGE_MODEL,
                            RecognizerIntent.LANGUAGE_MODEL_FREE_FORM
                    );
                    intent.putExtra(RecognizerIntent.EXTRA_LANGUAGE, "zh-CN");
                    intent.putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true);
                    intent.putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 3);
                    speechRecognizer.startListening(intent);
                } catch (Exception e) {
                    evalJs("if(window.__elaraVoiceError)window.__elaraVoiceError(-1);");
                }
            });
            return true;
        }

        @JavascriptInterface
        public void stopHeadlessSpeech() {
            runOnUiThread(() -> {
                if (speechRecognizer != null) {
                    try {
                        speechRecognizer.stopListening();
                    } catch (Exception ignored) {
                    }
                }
            });
        }

        @JavascriptInterface
        public void cancelHeadlessSpeech() {
            destroySpeechRecognizer();
        }

        @JavascriptInterface
        public boolean startSystemSpeechRecognition() {
            return startHeadlessSpeech();
        }

        @JavascriptInterface
        public boolean startWavRecord() {
            if (!hasAudioPermission()) {
                requestAudioPermission();
                return false;
            }
            synchronized (recLock) {
                if (recordingWav) {
                    return true;
                }
                int minBuf = AudioRecord.getMinBufferSize(
                        16000,
                        AudioFormat.CHANNEL_IN_MONO,
                        AudioFormat.ENCODING_PCM_16BIT
                );
                int bufSize = Math.max(minBuf * 2, 8192);
                try {
                    audioRecord = new AudioRecord(
                            MediaRecorder.AudioSource.MIC,
                            16000,
                            AudioFormat.CHANNEL_IN_MONO,
                            AudioFormat.ENCODING_PCM_16BIT,
                            bufSize
                    );
                    if (audioRecord.getState() != AudioRecord.STATE_INITIALIZED) {
                        audioRecord.release();
                        audioRecord = null;
                        return false;
                    }
                    pcmBuffer = new ByteArrayOutputStream();
                    recordingWav = true;
                    audioRecord.startRecording();
                    final AudioRecord ar = audioRecord;
                    final ByteArrayOutputStream out = pcmBuffer;
                    recThread = new Thread(() -> {
                        byte[] chunk = new byte[4096];
                        while (recordingWav && out.size() < 2_500_000) {
                            int n = ar.read(chunk, 0, chunk.length);
                            if (n > 0) {
                                out.write(chunk, 0, n);
                                long now = System.currentTimeMillis();
                                if (now - lastRmsPushMs >= 55L) {
                                    lastRmsPushMs = now;
                                    long sum = 0L;
                                    int samples = n / 2;
                                    for (int i = 0; i + 1 < n; i += 2) {
                                        short s = (short) (
                                                (chunk[i] & 0xFF) | (chunk[i + 1] << 8)
                                        );
                                        sum += (long) s * s;
                                    }
                                    double rms = samples > 0
                                            ? Math.sqrt(sum / (double) samples) : 0.0;
                                    int lvl = Math.max(
                                            0, Math.min(100, (int) Math.round(rms / 95.0))
                                    );
                                    evalJs("if(window.__elaraVoiceRms)"
                                            + "window.__elaraVoiceRms(" + lvl + ");");
                                }
                            }
                        }
                    });
                    recThread.start();
                    return true;
                } catch (Exception e) {
                    recordingWav = false;
                    return false;
                }
            }
        }

        @JavascriptInterface
        public String stopWavRecordBase64() {
            return stopWavRecordingInternal();
        }

        @JavascriptInterface
        public void speak(final String text) {
            if (text == null || text.trim().isEmpty()) {
                return;
            }
            runOnUiThread(() -> {
                if (ttsEngine != null && ttsReady) {
                    ttsEngine.speak(text, TextToSpeech.QUEUE_FLUSH, null, "elara_tts");
                }
            });
        }

        @JavascriptInterface
        public void stopSpeak() {
            runOnUiThread(() -> {
                if (ttsEngine != null) {
                    try {
                        ttsEngine.stop();
                    } catch (Exception ignored) {
                    }
                }
            });
        }
    }

    private final class SystemBarsBridge {
        @JavascriptInterface
        public String getInsetsJson() {
            JSONObject obj = new JSONObject();
            try {
                obj.put("top", insetTopDp);
                obj.put("bottom", insetBottomDp);
                obj.put("immersive", immersiveHidden);
                obj.put("isNative", true);
            } catch (Exception ignored) {
            }
            return obj.toString();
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

        @JavascriptInterface
        public void openLauncher() {
            runOnUiThread(() -> {
                if (bridge != null && bridge.getWebView() != null) {
                    bridge.getWebView().loadUrl("http://localhost/");
                }
            });
        }

        @JavascriptInterface
        public void downloadAndInstallApk(final String url) {
            if (url != null && !url.trim().isEmpty()) {
                MainActivity.this.downloadAndInstallApk(url.trim());
            }
        }

        @JavascriptInterface
        public void openExternalUrl(final String url) {
            if (url != null && !url.trim().isEmpty()) {
                MainActivity.this.openExternalUrl(url.trim());
            }
        }

        @JavascriptInterface
        public boolean hasCameraPermission() {
            return ContextCompat.checkSelfPermission(
                    MainActivity.this, Manifest.permission.CAMERA
            ) == PackageManager.PERMISSION_GRANTED;
        }

        @JavascriptInterface
        public boolean requestCameraPermission() {
            boolean granted = hasCameraPermission();
            if (!granted) {
                runOnUiThread(() -> ActivityCompat.requestPermissions(
                        MainActivity.this,
                        new String[]{Manifest.permission.CAMERA},
                        REQ_CAMERA
                ));
            }
            return granted;
        }

        @JavascriptInterface
        public void discoverLanHostsAsync(final String reqId) {
            bgPool.execute(() -> {
                String out = discoverLanHostsJson();
                evalJs("if(window.__elaraLanCb)window.__elaraLanCb("
                        + JSONObject.quote(reqId) + ","
                        + JSONObject.quote(out) + ");");
            });
        }

        @JavascriptInterface
        public String discoverLanHostsJson() {
            JSONArray found = new JSONArray();
            Set<String> seen = new HashSet<>();
            DatagramSocket sock = null;
            try {
                sock = new DatagramSocket();
                sock.setBroadcast(true);
                sock.setSoTimeout(260);
                byte[] probe = "ELARA_OMNI_DISCOVER".getBytes(StandardCharsets.UTF_8);
                Set<InetAddress> targets = new HashSet<>();
                targets.add(InetAddress.getByName("255.255.255.255"));
                Enumeration<NetworkInterface> ifaces = NetworkInterface.getNetworkInterfaces();
                while (ifaces != null && ifaces.hasMoreElements()) {
                    NetworkInterface ni = ifaces.nextElement();
                    if (!ni.isUp() || ni.isLoopback()) {
                        continue;
                    }
                    for (InterfaceAddress ia : ni.getInterfaceAddresses()) {
                        if (ia.getBroadcast() != null) {
                            targets.add(ia.getBroadcast());
                        }
                    }
                }
                for (InetAddress addr : targets) {
                    try {
                        sock.send(new DatagramPacket(probe, probe.length, addr, DISCOVERY_PORT));
                    } catch (Exception ignored) {
                    }
                }
                long deadline = System.currentTimeMillis() + 650L;
                byte[] buf = new byte[2048];
                while (System.currentTimeMillis() < deadline) {
                    DatagramPacket pkt = new DatagramPacket(buf, buf.length);
                    try {
                        sock.receive(pkt);
                        String txt = new String(
                                pkt.getData(), 0, pkt.getLength(), StandardCharsets.UTF_8
                        ).trim();
                        JSONObject item = new JSONObject(txt);
                        String url = item.optString("lan_url", "");
                        if (!url.isEmpty() && seen.add(url)) {
                            found.put(item);
                        }
                    } catch (Exception timeoutOrBad) {
                        break;
                    }
                }
            } catch (Exception ignored) {
            } finally {
                if (sock != null) {
                    sock.close();
                }
            }
            return found.toString();
        }
    }

    private final class DeviceControlBridge {
        @JavascriptInterface
        public String getDeviceStatusJson() {
            JSONObject obj = new JSONObject();
            try {
                Intent bat = registerReceiver(
                        null, new IntentFilter(Intent.ACTION_BATTERY_CHANGED)
                );
                int lvl = bat != null ? bat.getIntExtra(BatteryManager.EXTRA_LEVEL, -1) : -1;
                int scale = bat != null ? bat.getIntExtra(BatteryManager.EXTRA_SCALE, 100) : 100;
                int status = bat != null ? bat.getIntExtra(BatteryManager.EXTRA_STATUS, -1) : -1;
                boolean charging = status == BatteryManager.BATTERY_STATUS_CHARGING
                        || status == BatteryManager.BATTERY_STATUS_FULL;
                int pct = (lvl >= 0 && scale > 0) ? Math.round(lvl * 100f / scale) : -1;
                StatFs sf = new StatFs(Environment.getDataDirectory().getPath());
                double freeGb = Math.round(sf.getAvailableBytes() / 107374182.4) / 10.0;
                double totalGb = Math.round(sf.getTotalBytes() / 107374182.4) / 10.0;
                AudioManager am = (AudioManager) getSystemService(Context.AUDIO_SERVICE);
                int volPct = -1;
                if (am != null) {
                    int maxV = am.getStreamMaxVolume(AudioManager.STREAM_MUSIC);
                    int curV = am.getStreamVolume(AudioManager.STREAM_MUSIC);
                    if (maxV > 0) {
                        volPct = Math.round(curV * 100f / maxV);
                    }
                }
                obj.put("ok", true);
                obj.put("device", Build.MANUFACTURER + " " + Build.MODEL);
                obj.put("android_version", Build.VERSION.RELEASE);
                obj.put("android_sdk", Build.VERSION.SDK_INT);
                obj.put("battery_pct", pct);
                obj.put("charging", charging);
                obj.put("storage_free_gb", freeGb);
                obj.put("storage_total_gb", totalGb);
                obj.put("media_volume_pct", volPct);
                obj.put("accessibility_enabled", ElaraAccessibilityService.isRunning());
            } catch (Exception e) {
                try {
                    obj.put("ok", false);
                    obj.put("error", e.getMessage());
                } catch (Exception ignored) {
                }
            }
            return obj.toString();
        }

        @JavascriptInterface
        public String setAlarmJson(int hour, int minute, String message) {
            JSONObject obj = new JSONObject();
            try {
                final int h = Math.max(0, Math.min(23, hour));
                final int m = Math.max(0, Math.min(59, minute));
                final String msg = (message == null || message.trim().isEmpty())
                        ? "ELARA 提醒" : message.trim();
                runOnUiThread(() -> {
                    try {
                        Intent intent = new Intent(AlarmClock.ACTION_SET_ALARM);
                        intent.putExtra(AlarmClock.EXTRA_HOUR, h);
                        intent.putExtra(AlarmClock.EXTRA_MINUTES, m);
                        intent.putExtra(AlarmClock.EXTRA_MESSAGE, msg);
                        intent.putExtra(AlarmClock.EXTRA_SKIP_UI, true);
                        intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                        startActivity(intent);
                    } catch (Exception ignored) {
                    }
                });
                obj.put("ok", true);
                obj.put("message", String.format(
                        Locale.US, "已设定系统闹钟 %02d:%02d（%s）", h, m, msg
                ));
            } catch (Exception e) {
                try {
                    obj.put("ok", false);
                    obj.put("message", "设闹钟失败：" + e.getMessage());
                } catch (Exception ignored) {
                }
            }
            return obj.toString();
        }

        @JavascriptInterface
        public String setTimerJson(int seconds, String message) {
            JSONObject obj = new JSONObject();
            try {
                final int sec = Math.max(5, Math.min(86400, seconds));
                final String msg = (message == null || message.trim().isEmpty())
                        ? "ELARA 倒计时" : message.trim();
                runOnUiThread(() -> {
                    try {
                        Intent intent = new Intent(AlarmClock.ACTION_SET_TIMER);
                        intent.putExtra(AlarmClock.EXTRA_LENGTH, sec);
                        intent.putExtra(AlarmClock.EXTRA_MESSAGE, msg);
                        intent.putExtra(AlarmClock.EXTRA_SKIP_UI, true);
                        intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                        startActivity(intent);
                    } catch (Exception ignored) {
                    }
                });
                obj.put("ok", true);
                obj.put("message", "已启动系统倒计时 " + sec + " 秒（" + msg + "）");
            } catch (Exception e) {
                try {
                    obj.put("ok", false);
                    obj.put("message", "启动倒计时失败：" + e.getMessage());
                } catch (Exception ignored) {
                }
            }
            return obj.toString();
        }

        @JavascriptInterface
        public String mediaControlJson(String cmd) {
            JSONObject obj = new JSONObject();
            try {
                AudioManager am = (AudioManager) getSystemService(Context.AUDIO_SERVICE);
                if (am == null) {
                    obj.put("ok", false);
                    obj.put("message", "音频服务不可用");
                    return obj.toString();
                }
                String c = cmd == null ? "" : cmd.trim().toLowerCase(Locale.ROOT);
                int keyCode = -1;
                String label = c;
                if ("next".equals(c)) {
                    keyCode = KeyEvent.KEYCODE_MEDIA_NEXT;
                    label = "已切换下一首音乐";
                } else if ("previous".equals(c) || "prev".equals(c)) {
                    keyCode = KeyEvent.KEYCODE_MEDIA_PREVIOUS;
                    label = "已切换上一首音乐";
                } else if ("play_pause".equals(c) || "toggle".equals(c)) {
                    keyCode = KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE;
                    label = "已切换播放/暂停";
                } else if ("pause".equals(c)) {
                    keyCode = KeyEvent.KEYCODE_MEDIA_PAUSE;
                    label = "已暂停音乐播放";
                } else if ("play".equals(c)) {
                    keyCode = KeyEvent.KEYCODE_MEDIA_PLAY;
                    label = "已开始音乐播放";
                } else if ("volume_up".equals(c)) {
                    am.adjustStreamVolume(
                            AudioManager.STREAM_MUSIC, AudioManager.ADJUST_RAISE, 0
                    );
                    obj.put("ok", true);
                    obj.put("message", "已调高媒体音量");
                    return obj.toString();
                } else if ("volume_down".equals(c)) {
                    am.adjustStreamVolume(
                            AudioManager.STREAM_MUSIC, AudioManager.ADJUST_LOWER, 0
                    );
                    obj.put("ok", true);
                    obj.put("message", "已调低媒体音量");
                    return obj.toString();
                }
                if (keyCode < 0) {
                    obj.put("ok", false);
                    obj.put("message", "不支持的媒体控制指令：" + cmd);
                    return obj.toString();
                }
                long now = SystemClock.uptimeMillis();
                am.dispatchMediaKeyEvent(new KeyEvent(now, now, KeyEvent.ACTION_DOWN, keyCode, 0));
                am.dispatchMediaKeyEvent(new KeyEvent(now, now, KeyEvent.ACTION_UP, keyCode, 0));
                obj.put("ok", true);
                obj.put("message", label);
            } catch (Exception e) {
                try {
                    obj.put("ok", false);
                    obj.put("message", "媒体控制失败：" + e.getMessage());
                } catch (Exception ignored) {
                }
            }
            return obj.toString();
        }

        @JavascriptInterface
        public String clipboardJson(String action, String text) {
            JSONObject obj = new JSONObject();
            try {
                ClipboardManager cm = (ClipboardManager) getSystemService(
                        Context.CLIPBOARD_SERVICE
                );
                if (cm == null) {
                    obj.put("ok", false);
                    obj.put("message", "剪贴板服务不可用");
                    return obj.toString();
                }
                if ("set".equals(action)) {
                    final String val = text == null ? "" : text;
                    runOnUiThread(() -> cm.setPrimaryClip(ClipData.newPlainText("ELARA", val)));
                    obj.put("ok", true);
                    obj.put("message", "已写入手机剪贴板");
                } else {
                    String cur = "";
                    ClipData cd = cm.getPrimaryClip();
                    if (cd != null && cd.getItemCount() > 0 && cd.getItemAt(0).getText() != null) {
                        cur = cd.getItemAt(0).getText().toString();
                    }
                    obj.put("ok", true);
                    obj.put("text", cur);
                }
            } catch (Exception e) {
                try {
                    obj.put("ok", false);
                    obj.put("message", e.getMessage());
                } catch (Exception ignored) {
                }
            }
            return obj.toString();
        }

        @JavascriptInterface
        public String sendNotificationJson(String title, String body) {
            JSONObject obj = new JSONObject();
            try {
                NotificationManager nm = (NotificationManager) getSystemService(
                        Context.NOTIFICATION_SERVICE
                );
                if (nm == null) {
                    obj.put("ok", false);
                    obj.put("message", "通知服务不可用");
                    return obj.toString();
                }
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                    NotificationChannel ch = new NotificationChannel(
                            NOTIF_CHANNEL_ID, "ELARA 提醒与定时任务",
                            NotificationManager.IMPORTANCE_HIGH
                    );
                    nm.createNotificationChannel(ch);
                }
                NotificationCompat.Builder nb = new NotificationCompat.Builder(
                        MainActivity.this, NOTIF_CHANNEL_ID
                )
                        .setSmallIcon(android.R.drawable.ic_dialog_info)
                        .setContentTitle(title == null || title.isEmpty() ? "ELARA Omni" : title)
                        .setContentText(body == null ? "" : body)
                        .setPriority(NotificationCompat.PRIORITY_HIGH)
                        .setAutoCancel(true);
                nm.notify((int) (System.currentTimeMillis() & 0x7FFFF), nb.build());
                obj.put("ok", true);
                obj.put("message", "已发送手机系统通知");
            } catch (Exception e) {
                try {
                    obj.put("ok", false);
                    obj.put("message", e.getMessage());
                } catch (Exception ignored) {
                }
            }
            return obj.toString();
        }

        @JavascriptInterface
        public String openSystemPanelJson(String panel) {
            JSONObject obj = new JSONObject();
            try {
                String p = panel == null ? "" : panel.trim().toLowerCase(Locale.ROOT);
                if ("quick_settings".equals(p) || "screen_record".equals(p)) {
                    ElaraAccessibilityService svc = ElaraAccessibilityService.getInstance();
                    if (svc != null) {
                        svc.performGlobalAction(
                                android.accessibilityservice.AccessibilityService
                                        .GLOBAL_ACTION_QUICK_SETTINGS
                        );
                        obj.put("ok", true);
                        obj.put(
                                "message",
                                "已下拉手机快捷控制中心（可直接点「屏幕录制」开始录屏）"
                        );
                        return obj.toString();
                    }
                }
                final String act;
                if ("wifi".equals(p)) {
                    act = Settings.ACTION_WIFI_SETTINGS;
                } else if ("bluetooth".equals(p)) {
                    act = Settings.ACTION_BLUETOOTH_SETTINGS;
                } else if ("volume".equals(p) || "sound".equals(p)) {
                    act = Settings.ACTION_SOUND_SETTINGS;
                } else if ("display".equals(p)) {
                    act = Settings.ACTION_DISPLAY_SETTINGS;
                } else if ("accessibility".equals(p)) {
                    act = Settings.ACTION_ACCESSIBILITY_SETTINGS;
                } else if ("alarm".equals(p)) {
                    act = AlarmClock.ACTION_SHOW_ALARMS;
                } else {
                    act = Settings.ACTION_SETTINGS;
                }
                runOnUiThread(() -> {
                    try {
                        Intent i = new Intent(act);
                        i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                        startActivity(i);
                    } catch (Exception ignored) {
                    }
                });
                obj.put("ok", true);
                obj.put("message", "已打开系统面板：" + p);
            } catch (Exception e) {
                try {
                    obj.put("ok", false);
                    obj.put("message", e.getMessage());
                } catch (Exception ignored) {
                }
            }
            return obj.toString();
        }
    }

    private final class NativeAuthBridge {
        @JavascriptInterface
        public String startLoopbackCallback() {
            closeOauthServer();
            try {
                final ServerSocket srv = new ServerSocket(
                        0, 4, InetAddress.getByName("127.0.0.1")
                );
                srv.setSoTimeout(300000);
                oauthServer = srv;
                final int port = srv.getLocalPort();
                bgPool.execute(() -> {
                    try {
                        long deadline = System.currentTimeMillis() + 300000L;
                        while (oauthServer == srv && System.currentTimeMillis() < deadline) {
                            Socket sock = srv.accept();
                            try {
                                sock.setSoTimeout(5000);
                                BufferedReader br = new BufferedReader(
                                        new InputStreamReader(
                                                sock.getInputStream(), StandardCharsets.UTF_8
                                        )
                                );
                                String reqLine = br.readLine();
                                if (reqLine == null) {
                                    sock.close();
                                    continue;
                                }
                                String[] parts = reqLine.split(" ");
                                String rawPath = parts.length >= 2 ? parts[1] : "/";
                                String code = "";
                                String st = "";
                                int qIdx = rawPath.indexOf('?');
                                if (qIdx >= 0) {
                                    String qs = rawPath.substring(qIdx + 1);
                                    for (String kv : qs.split("&")) {
                                        int eq = kv.indexOf('=');
                                        if (eq <= 0) {
                                            continue;
                                        }
                                        String k = URLDecoder.decode(
                                                kv.substring(0, eq), "UTF-8"
                                        );
                                        String v = URLDecoder.decode(
                                                kv.substring(eq + 1), "UTF-8"
                                        );
                                        if ("code".equals(k)) {
                                            code = v;
                                        } else if ("state".equals(k)) {
                                            st = v;
                                        }
                                    }
                                }
                                boolean hit = rawPath.startsWith("/oauth/callback")
                                        && !code.isEmpty();
                                String html = hit
                                        ? "<!doctype html><html><meta charset='utf-8'>"
                                          + "<meta name='viewport' content='width=device-width,"
                                          + "initial-scale=1'><body style='font-family:sans-serif;"
                                          + "text-align:center;padding:56px 22px;"
                                          + "background:#EBF1FE;color:#181C26'>"
                                          + "<h2>DeepSeek 账号授权成功</h2>"
                                          + "<p>正在返回 ELARA Omni，余额与模型将自动同步…</p>"
                                          + "</body></html>"
                                        : "<!doctype html><html><body>OK</body></html>";
                                byte[] bodyBytes = html.getBytes(StandardCharsets.UTF_8);
                                OutputStream out = sock.getOutputStream();
                                String hdr = "HTTP/1.1 200 OK\\r\\n"
                                        + "Content-Type: text/html; charset=utf-8\\r\\n"
                                        + "Content-Length: " + bodyBytes.length + "\\r\\n"
                                        + "Connection: close\\r\\n\\r\\n";
                                out.write(hdr.getBytes(StandardCharsets.US_ASCII));
                                out.write(bodyBytes);
                                out.flush();
                                sock.close();
                                if (hit) {
                                    final String fCode = code;
                                    final String fSt = st;
                                    evalJs("if(window.__elaraOAuthCallback)"
                                            + "window.__elaraOAuthCallback("
                                            + JSONObject.quote(fCode) + ","
                                            + JSONObject.quote(fSt) + ");");
                                    runOnUiThread(() -> {
                                        try {
                                            Intent back = new Intent(
                                                    MainActivity.this, MainActivity.class
                                            );
                                            back.addFlags(
                                                    Intent.FLAG_ACTIVITY_REORDER_TO_FRONT
                                                            | Intent.FLAG_ACTIVITY_SINGLE_TOP
                                            );
                                            startActivity(back);
                                        } catch (Exception ignored) {
                                        }
                                    });
                                    break;
                                }
                            } catch (Exception ignored) {
                                try {
                                    sock.close();
                                } catch (Exception ignored2) {
                                }
                            }
                        }
                    } catch (Exception ignored) {
                    } finally {
                        closeOauthServer();
                    }
                });
                return "http://127.0.0.1:" + port;
            } catch (Exception e) {
                return "";
            }
        }

        @JavascriptInterface
        public void stopLoopbackCallback() {
            closeOauthServer();
        }
    }

    private final class WidgetBridge {
        @JavascriptInterface
        public boolean syncTasksJson(String tasksJson, String title) {
            try {
                ElaraPlanWidgetProvider.saveAndRefresh(MainActivity.this, tasksJson, title);
                return true;
            } catch (Exception e) {
                return false;
            }
        }

        @JavascriptInterface
        public boolean requestPinWidget() {
            try {
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                    AppWidgetManager mgr = AppWidgetManager.getInstance(MainActivity.this);
                    if (mgr != null && mgr.isRequestPinAppWidgetSupported()) {
                        ComponentName provider = new ComponentName(
                                MainActivity.this, ElaraPlanWidgetProvider.class
                        );
                        return mgr.requestPinAppWidget(provider, null, null);
                    }
                }
            } catch (Exception ignored) {
            }
            return false;
        }

        @JavascriptInterface
        public String consumePendingView() {
            String v = pendingOpenView;
            pendingOpenView = "";
            return v == null ? "" : v;
        }
    }

    private final class PhoneControlBridge {
        @JavascriptInterface
        public String getStatusJson() {
            JSONObject obj = new JSONObject();
            DisplayMetrics dm = getResources().getDisplayMetrics();
            try {
                obj.put("is_native", true);
                obj.put("accessibility_enabled", ElaraAccessibilityService.isRunning());
                obj.put("screen_w", dm.widthPixels);
                obj.put("screen_h", dm.heightPixels);
                obj.put("android_sdk", Build.VERSION.SDK_INT);
                obj.put("device_name", Build.MANUFACTURER + " " + Build.MODEL);
                obj.put("foreground_package", ElaraAccessibilityService.getLastPackage());
            } catch (Exception ignored) {
            }
            return obj.toString();
        }

        @JavascriptInterface
        public void openAccessibilitySettings() {
            runOnUiThread(() -> {
                Intent intent = new Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS);
                intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                startActivity(intent);
            });
        }

        @JavascriptInterface
        public String listAppsJson(String query) {
            JSONArray arr = new JSONArray();
            String q = query == null ? "" : query.trim().toLowerCase(Locale.ROOT);
            try {
                PackageManager pm = getPackageManager();
                Intent main = new Intent(Intent.ACTION_MAIN, null);
                main.addCategory(Intent.CATEGORY_LAUNCHER);
                List<ResolveInfo> list = pm.queryIntentActivities(main, 0);
                for (ResolveInfo ri : list) {
                    String pkg = ri.activityInfo.packageName;
                    String label = ri.loadLabel(pm).toString();
                    if (!q.isEmpty()
                            && !label.toLowerCase(Locale.ROOT).contains(q)
                            && !pkg.toLowerCase(Locale.ROOT).contains(q)) {
                        continue;
                    }
                    JSONObject item = new JSONObject();
                    item.put("name", label);
                    item.put("package", pkg);
                    arr.put(item);
                    if (arr.length() >= 80) {
                        break;
                    }
                }
            } catch (Exception ignored) {
            }
            return arr.toString();
        }

        @JavascriptInterface
        public String launchAppJson(String queryOrPkg) {
            JSONObject res = new JSONObject();
            try {
                String q = queryOrPkg == null ? "" : queryOrPkg.trim();
                PackageManager pm = getPackageManager();
                Intent direct = pm.getLaunchIntentForPackage(q);
                String matchedName = q;
                String matchedPkg = q;
                if (direct == null) {
                    String low = q.toLowerCase(Locale.ROOT);
                    Intent main = new Intent(Intent.ACTION_MAIN, null);
                    main.addCategory(Intent.CATEGORY_LAUNCHER);
                    List<ResolveInfo> list = pm.queryIntentActivities(main, 0);
                    for (ResolveInfo ri : list) {
                        String pkg = ri.activityInfo.packageName;
                        String label = ri.loadLabel(pm).toString();
                        if (label.toLowerCase(Locale.ROOT).equals(low)
                                || label.toLowerCase(Locale.ROOT).contains(low)
                                || pkg.toLowerCase(Locale.ROOT).contains(low)) {
                            direct = pm.getLaunchIntentForPackage(pkg);
                            matchedName = label;
                            matchedPkg = pkg;
                            if (direct != null) {
                                break;
                            }
                        }
                    }
                }
                if (direct == null) {
                    res.put("ok", false);
                    res.put("message", "手机上未找到匹配应用：" + q);
                    return res.toString();
                }
                direct.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                startActivity(direct);
                res.put("ok", true);
                res.put("package", matchedPkg);
                res.put("message", "已在手机上打开：" + matchedName + " (" + matchedPkg + ")");
            } catch (Exception e) {
                try {
                    res.put("ok", false);
                    res.put("message", "启动应用失败：" + e.getMessage());
                } catch (Exception ignored) {
                }
            }
            return res.toString();
        }

        @JavascriptInterface
        public String executeActionJson(String actionJson) {
            JSONObject res = new JSONObject();
            try {
                JSONObject req = new JSONObject(actionJson);
                String action = req.optString("action", "");
                if ("list_apps".equals(action)) {
                    res.put("ok", true);
                    res.put("apps", new JSONArray(listAppsJson(req.optString("query", ""))));
                    return res.toString();
                }
                if ("launch_app".equals(action)) {
                    return launchAppJson(req.optString("target", ""));
                }
                ElaraAccessibilityService svc = ElaraAccessibilityService.getInstance();
                if (svc == null) {
                    res.put("ok", false);
                    res.put("message", "手机无障碍服务未开启，请先授权 ELARA Omni 手机操控。");
                    return res.toString();
                }
                switch (action) {
                    case "ui_tree": {
                        JSONObject tree = svc.dumpUiTree(req.optInt("max_nodes", 90));
                        if (req.optBoolean("with_screenshot", false)) {
                            tree.put("jpeg_b64", svc.captureScreenshotBase64());
                        }
                        return tree.toString();
                    }
                    case "screenshot": {
                        String b64 = svc.captureScreenshotBase64();
                        res.put("ok", !b64.isEmpty());
                        res.put("jpeg_b64", b64);
                        if (b64.isEmpty()) {
                            res.put("message", "截屏需要 Android 11+ 且已开启无障碍服务。");
                        }
                        return res.toString();
                    }
                    case "tap": {
                        float x = (float) req.optDouble("x", 0);
                        float y = (float) req.optDouble("y", 0);
                        boolean ok = svc.tap(x, y, 70L);
                        String msg = ok
                                ? "已点击手机坐标 (" + Math.round(x) + ", " + Math.round(y) + ")"
                                : "点击手势派发失败";
                        res.put("ok", ok);
                        res.put("message", msg);
                        return res.toString();
                    }
                    case "long_press": {
                        float x = (float) req.optDouble("x", 0);
                        float y = (float) req.optDouble("y", 0);
                        long ms = req.optLong("duration_ms", 650L);
                        boolean ok = svc.tap(x, y, ms);
                        String msg = ok
                                ? "已长按手机坐标 (" + Math.round(x) + ", " + Math.round(y) + ")"
                                : "长按失败";
                        res.put("ok", ok);
                        res.put("message", msg);
                        return res.toString();
                    }
                    case "swipe": {
                        float x1 = (float) req.optDouble("x1", 0);
                        float y1 = (float) req.optDouble("y1", 0);
                        float x2 = (float) req.optDouble("x2", 0);
                        float y2 = (float) req.optDouble("y2", 0);
                        long ms = req.optLong("duration_ms", 320L);
                        boolean ok = svc.swipe(x1, y1, x2, y2, ms);
                        res.put("ok", ok);
                        res.put("message", ok ? "已在手机屏幕完成滑动" : "滑动手势派发失败");
                        return res.toString();
                    }
                    case "input_text": {
                        String text = req.optString("text", "");
                        boolean ok = svc.inputText(text);
                        String msg = ok
                                ? "已在手机输入框填入文本"
                                : "未找到可编辑输入框，请先点击输入框再输入";
                        res.put("ok", ok);
                        res.put("message", msg);
                        return res.toString();
                    }
                    case "global_key": {
                        String key = req.optString("key", "back");
                        boolean ok = svc.performKey(key);
                        res.put("ok", ok);
                        res.put("message", ok ? "已触发手机系统键：" + key : "未知系统键：" + key);
                        return res.toString();
                    }
                    default:
                        res.put("ok", false);
                        res.put("message", "不支持的手机动作：" + action);
                        return res.toString();
                }
            } catch (Exception e) {
                try {
                    res.put("ok", false);
                    res.put("message", "手机操控执行异常：" + e.getMessage());
                } catch (Exception ignored) {
                }
                return res.toString();
            }
        }
    }
}
"""


def _sync_full_web_ui(mobile_dir: Path) -> None:
    """Copy the ENTIRE full elara_omni/web UI into mobile_app/www so standalone == full UI."""
    web_src = mobile_dir.parent / "elara_omni" / "web"
    www_dst = mobile_dir / "www"
    if not web_src.is_dir():
        return
    www_dst.mkdir(parents=True, exist_ok=True)
    for item in web_src.iterdir():
        dst = www_dst / item.name
        if item.is_dir():
            if dst.exists():
                shutil.rmtree(dst)
            shutil.copytree(item, dst)
        else:
            shutil.copy2(item, dst)


def patch_android_project(mobile_dir: Path) -> None:
    """Bundle full web UI + jsQR and patch Android project for APK install, voice & phone CUA."""
    version = json.loads((mobile_dir / "package.json").read_text(encoding="utf-8"))["version"]
    major, minor, patch = map(int, version.split("."))
    code = major * 1000000 + minor * 1000 + patch

    _sync_full_web_ui(mobile_dir)

    jsqr_src = mobile_dir / "node_modules" / "jsqr" / "dist" / "jsQR.js"
    if jsqr_src.is_file():
        (mobile_dir / "www").mkdir(parents=True, exist_ok=True)
        shutil.copy2(jsqr_src, mobile_dir / "www" / "jsQR.js")

    gradle = mobile_dir / "android" / "app" / "build.gradle"
    g_txt = gradle.read_text(encoding="utf-8")
    g_txt, c = re.subn(r"versionCode\s+\d+", f"versionCode {code}", g_txt)
    g_txt, n = re.subn(r'versionName\s+"[^"]+"', f'versionName "{version}"', g_txt)
    if c != 1 or n != 1:
        raise RuntimeError(f"Unexpected build.gradle replacements: code={c}, name={n}")
    ks_src = mobile_dir / "elara-debug.p12"
    ks_dst = mobile_dir / "android" / "app" / "elara-debug.p12"
    if ks_src.is_file():
        ks_dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ks_src, ks_dst)
    if ks_dst.is_file() and "elara-debug.p12" not in g_txt and "buildTypes {" in g_txt:
        signing_block = (
            "    signingConfigs {\n"
            "        debug {\n"
            '            storeFile file("elara-debug.p12")\n'
            '            storeType "PKCS12"\n'
            '            storePassword "android"\n'
            '            keyAlias "androiddebugkey"\n'
            '            keyPassword "android"\n'
            "        }\n"
            "    }\n"
            "    buildTypes {\n"
            "        debug {\n"
            "            signingConfig signingConfigs.debug\n"
            "        }\n"
        )
        g_txt = g_txt.replace("    buildTypes {", signing_block, 1)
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
    for perm in (
        "android.permission.RECORD_AUDIO",
        "android.permission.CAMERA",
        "android.permission.QUERY_ALL_PACKAGES",
        "android.permission.REQUEST_INSTALL_PACKAGES",
        "com.android.alarm.permission.SET_ALARM",
        "android.permission.POST_NOTIFICATIONS",
    ):
        if perm not in m_txt:
            m_txt = m_txt.replace(
                'android.permission.INTERNET" />',
                f'android.permission.INTERNET" />\n    <uses-permission android:name="{perm}" />',
                1,
            )
    if "<queries>" not in m_txt and "<application" in m_txt:
        queries_xml = (
            "    <queries>\n"
            "        <intent>\n"
            '            <action android:name="android.intent.action.MAIN" />\n'
            '            <category android:name="android.intent.category.LAUNCHER" />\n'
            "        </intent>\n"
            "        <intent>\n"
            '            <action android:name="android.speech.action.RECOGNIZE_SPEECH" />\n'
            "        </intent>\n"
            "        <intent>\n"
            '            <action android:name="android.speech.RecognitionService" />\n'
            "        </intent>\n"
            "    </queries>\n\n    "
        )
        m_txt = m_txt.replace("<application", f"{queries_xml}<application", 1)
    if "ElaraAccessibilityService" not in m_txt and "</application>" in m_txt:
        service_xml = (
            "        <service\n"
            '            android:name=".ElaraAccessibilityService"\n'
            '            android:exported="false"\n'
            '            android:label="ELARA Omni 手机操控"\n'
            '            android:permission="android.permission.BIND_ACCESSIBILITY_SERVICE">\n'
            "            <intent-filter>\n"
            '                <action android:name="android.accessibilityservice.'
            'AccessibilityService" />\n'
            "            </intent-filter>\n"
            "            <meta-data\n"
            '                android:name="android.accessibilityservice"\n'
            '                android:resource="@xml/elara_accessibility_config" />\n'
            "        </service>\n"
            "    </application>"
        )
        m_txt = m_txt.replace("</application>", service_xml, 1)
    if "ElaraPlanWidgetProvider" not in m_txt and "</application>" in m_txt:
        widget_xml = (
            "        <receiver\n"
            '            android:name=".ElaraPlanWidgetProvider"\n'
            '            android:exported="true"\n'
            '            android:label="ELARA 今日规划">\n'
            "            <intent-filter>\n"
            '                <action android:name="android.appwidget.action.APPWIDGET_UPDATE" />\n'
            "            </intent-filter>\n"
            "            <meta-data\n"
            '                android:name="android.appwidget.provider"\n'
            '                android:resource="@xml/elara_plan_widget_info" />\n'
            "        </receiver>\n"
            "    </application>"
        )
        m_txt = m_txt.replace("</application>", widget_xml, 1)
    manifest.write_text(m_txt, encoding="utf-8")

    res_dir = mobile_dir / "android" / "app" / "src" / "main" / "res"
    xml_dir = res_dir / "xml"
    xml_dir.mkdir(parents=True, exist_ok=True)
    (xml_dir / "elara_accessibility_config.xml").write_text(
        ACCESSIBILITY_CONFIG_XML, encoding="utf-8"
    )
    (xml_dir / "file_paths.xml").write_text(FILE_PATHS_XML, encoding="utf-8")
    (xml_dir / "elara_plan_widget_info.xml").write_text(PLAN_WIDGET_INFO_XML, encoding="utf-8")

    drawable_dir = res_dir / "drawable"
    drawable_dir.mkdir(parents=True, exist_ok=True)
    (drawable_dir / "elara_widget_bg.xml").write_text(WIDGET_BG_XML, encoding="utf-8")
    (drawable_dir / "elara_widget_badge.xml").write_text(WIDGET_BADGE_XML, encoding="utf-8")

    layout_dir = res_dir / "layout"
    layout_dir.mkdir(parents=True, exist_ok=True)
    (layout_dir / "elara_plan_widget.xml").write_text(PLAN_WIDGET_LAYOUT_XML, encoding="utf-8")

    strings = res_dir / "values" / "strings.xml"
    if strings.is_file():
        st_txt = strings.read_text(encoding="utf-8")
        if "elara_accessibility_desc" not in st_txt and "</resources>" in st_txt:
            desc_line = (
                '    <string name="elara_accessibility_desc">'
                "允许 ELARA Omni 在你开启手机操控后读取屏幕控件、点击滑动输入及启动手机应用。"
                "</string>\n</resources>"
            )
            strings.write_text(st_txt.replace("</resources>", desc_line, 1), encoding="utf-8")

    styles = res_dir / "values" / "styles.xml"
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

    java_pkg = mobile_dir / "android" / "app" / "src" / "main" / "java" / "ai" / "elara" / "omni"
    java_pkg.mkdir(parents=True, exist_ok=True)
    (java_pkg / "ElaraAccessibilityService.java").write_text(
        ACCESSIBILITY_SERVICE_JAVA, encoding="utf-8"
    )
    (java_pkg / "ElaraPlanWidgetProvider.java").write_text(
        PLAN_WIDGET_PROVIDER_JAVA, encoding="utf-8"
    )
    (java_pkg / "MainActivity.java").write_text(MAIN_ACTIVITY_JAVA, encoding="utf-8")


if __name__ == "__main__":
    patch_android_project(Path(__file__).resolve().parent.parent)
