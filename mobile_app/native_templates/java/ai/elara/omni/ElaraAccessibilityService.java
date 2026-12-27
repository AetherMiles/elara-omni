package ai.elara.omni;

import android.accessibilityservice.AccessibilityService;
import android.accessibilityservice.GestureDescription;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.content.pm.ResolveInfo;
import android.graphics.Bitmap;
import android.graphics.Path;
import android.graphics.Rect;
import android.hardware.HardwareBuffer;
import android.media.AudioManager;
import android.os.Build;
import android.os.Bundle;
import android.os.SystemClock;
import android.util.Base64;
import android.util.DisplayMetrics;
import android.view.Display;
import android.view.KeyEvent;
import android.view.accessibility.AccessibilityEvent;
import android.view.accessibility.AccessibilityNodeInfo;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.Inet4Address;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.NetworkInterface;
import java.net.Proxy;
import java.net.Socket;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.ArrayDeque;
import java.util.Enumeration;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;
import org.json.JSONArray;
import org.json.JSONObject;

public class ElaraAccessibilityService extends AccessibilityService {
    private static final String PREFS_NAME = "elara_bridge_prefs";
    private static final String KEY_ORIGIN = "pc_origin";
    private static final String KEY_TOKEN = "pc_token";

    private static volatile ElaraAccessibilityService instance;
    private static volatile String lastPackage = "";
    private volatile boolean bridgeRunning = false;
    private Thread bridgeThread = null;

    public static ElaraAccessibilityService getInstance() {
        return instance;
    }

    public static boolean isRunning() {
        return instance != null;
    }

    public static String getLastPackage() {
        return lastPackage == null ? "" : lastPackage;
    }

    public static void configurePcBridge(Context ctx, String origin, String token) {
        if (ctx == null) {
            return;
        }
        String cleanOrigin = origin == null ? "" : origin.trim();
        while (cleanOrigin.endsWith("/")) {
            cleanOrigin = cleanOrigin.substring(0, cleanOrigin.length() - 1);
        }
        String cleanToken = token == null ? "" : token.trim();
        SharedPreferences prefs = ctx.getApplicationContext()
                .getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE);
        prefs.edit()
                .putString(KEY_ORIGIN, cleanOrigin)
                .putString(KEY_TOKEN, cleanToken)
                .apply();
        ElaraAccessibilityService svc = instance;
        if (svc != null && !cleanOrigin.isEmpty()) {
            svc.ensureBridgeThread();
        }
    }

    @Override
    protected void onServiceConnected() {
        super.onServiceConnected();
        instance = this;
        ensureBridgeThread();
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
        bridgeRunning = false;
        Thread t = bridgeThread;
        bridgeThread = null;
        if (t != null) {
            t.interrupt();
        }
        if (instance == this) {
            instance = null;
        }
        super.onDestroy();
    }

    private synchronized void ensureBridgeThread() {
        if (bridgeRunning && bridgeThread != null && bridgeThread.isAlive()) {
            return;
        }
        bridgeRunning = true;
        bridgeThread = new Thread(this::runNativeBridgeLoop, "elara-bg-phone-bridge");
        bridgeThread.setDaemon(true);
        bridgeThread.start();
    }

    private void runNativeBridgeLoop() {
        long lastHbMs = 0L;
        int failStreak = 0;
        while (bridgeRunning && instance == this) {
            try {
                SharedPreferences prefs = getApplicationContext()
                        .getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE);
                String origin = prefs.getString(KEY_ORIGIN, "");
                String token = prefs.getString(KEY_TOKEN, "");
                if (origin == null || origin.isEmpty() || !origin.startsWith("http")) {
                    Thread.sleep(5000L);
                    continue;
                }
                long now = System.currentTimeMillis();
                if (now - lastHbMs >= 8000L) {
                    JSONObject hb = new JSONObject();
                    DisplayMetrics dm = getResources().getDisplayMetrics();
                    hb.put("is_native", true);
                    hb.put("background_service", true);
                    hb.put("accessibility_enabled", true);
                    hb.put("screen_w", dm.widthPixels);
                    hb.put("screen_h", dm.heightPixels);
                    hb.put("android_sdk", Build.VERSION.SDK_INT);
                    hb.put("device_name", Build.MANUFACTURER + " " + Build.MODEL);
                    hb.put("foreground_package", getLastPackage());
                    String hbResp = httpRequest("POST", origin + "/api/phone/heartbeat", token, hb.toString());
                    if (hbResp != null) {
                        lastHbMs = now;
                        failStreak = 0;
                    } else {
                        failStreak = Math.min(8, failStreak + 1);
                    }
                }
                String pollRaw = httpRequest("GET", origin + "/api/phone/poll", token, null);
                if (pollRaw != null) {
                    failStreak = 0;
                    JSONObject parsed = new JSONObject(pollRaw);
                    JSONObject cmd = parsed.optJSONObject("command");
                    if (cmd != null && cmd.has("id") && cmd.has("params")) {
                        String cmdId = cmd.optString("id", "");
                        JSONObject params = cmd.optJSONObject("params");
                        JSONObject result = executeAction(params != null ? params : new JSONObject());
                        JSONObject post = new JSONObject();
                        post.put("id", cmdId);
                        post.put("result", result);
                        httpRequest("POST", origin + "/api/phone/result", token, post.toString());
                        Thread.sleep(160L);
                        continue;
                    }
                    Thread.sleep(1150L);
                } else {
                    failStreak = Math.min(8, failStreak + 1);
                    if (failStreak == 3 || failStreak == 6) {
                        String healed = tryHealDriftedOrigin(token);
                        if (healed != null && !healed.isEmpty() && !healed.equals(origin)) {
                            prefs.edit().putString(KEY_ORIGIN, healed).apply();
                            lastHbMs = 0L;
                            failStreak = 0;
                            continue;
                        }
                    }
                    long backoff = Math.min(10000L, 1500L * failStreak);
                    Thread.sleep(backoff);
                }
            } catch (InterruptedException ie) {
                break;
            } catch (Exception ignored) {
                try {
                    Thread.sleep(3000L);
                } catch (InterruptedException ie) {
                    break;
                }
            }
        }
    }

    private static boolean isPrivateLanHost(String host) {
        if (host == null || host.isEmpty()) {
            return false;
        }
        String h = host.toLowerCase(Locale.ROOT);
        if ("localhost".equals(h) || "127.0.0.1".equals(h)
                || h.startsWith("192.168.") || h.startsWith("10.")) {
            return true;
        }
        if (h.startsWith("172.")) {
            String[] p = h.split("\\.");
            if (p.length >= 2) {
                try {
                    int sec = Integer.parseInt(p[1]);
                    return sec >= 16 && sec <= 31;
                } catch (NumberFormatException ignored) {
                }
            }
        }
        return false;
    }

    private String tryHealDriftedOrigin(String token) {
        if (token == null || token.isEmpty()) {
            return "";
        }
        LinkedHashSet<String> cands = new LinkedHashSet<>();
        cands.add("127.0.0.1");
        try {
            Enumeration<NetworkInterface> ifaces = NetworkInterface.getNetworkInterfaces();
            while (ifaces != null && ifaces.hasMoreElements()) {
                NetworkInterface ni = ifaces.nextElement();
                if (!ni.isUp() || ni.isLoopback()) {
                    continue;
                }
                Enumeration<InetAddress> addrs = ni.getInetAddresses();
                while (addrs.hasMoreElements()) {
                    InetAddress ia = addrs.nextElement();
                    if (!(ia instanceof Inet4Address)) {
                        continue;
                    }
                    String myIp = ia.getHostAddress();
                    if (myIp == null || !isPrivateLanHost(myIp)) {
                        continue;
                    }
                    int dot = myIp.lastIndexOf('.');
                    if (dot <= 0) {
                        continue;
                    }
                    String pref = myIp.substring(0, dot + 1);
                    for (int i = 1; i <= 254; i++) {
                        String ip = pref + i;
                        if (!ip.equals(myIp)) {
                            cands.add(ip);
                        }
                    }
                }
            }
        } catch (Exception ignored) {
        }
        final AtomicReference<String> hit = new AtomicReference<>("");
        ExecutorService pool = Executors.newFixedThreadPool(36);
        for (final String ip : cands) {
            pool.execute(() -> {
                if (!hit.get().isEmpty()) {
                    return;
                }
                if (!"127.0.0.1".equals(ip)) {
                    try (Socket s = new Socket()) {
                        s.connect(new InetSocketAddress(ip, 8765), 220);
                    } catch (Exception ignored) {
                        return;
                    }
                }
                String base = "http://" + ip + ":8765";
                String okResp = httpRequest("GET", base + "/api/phone/status", token, null);
                if (okResp != null && okResp.contains("connected")) {
                    hit.compareAndSet("", base);
                }
            });
        }
        pool.shutdown();
        try {
            pool.awaitTermination(2200L, TimeUnit.MILLISECONDS);
        } catch (InterruptedException ignored) {
        }
        pool.shutdownNow();
        return hit.get();
    }

    private String httpRequest(String method, String rawUrl, String token, String body) {
        HttpURLConnection conn = null;
        try {
            URL u = new URL(rawUrl);
            conn = isPrivateLanHost(u.getHost())
                    ? (HttpURLConnection) u.openConnection(Proxy.NO_PROXY)
                    : (HttpURLConnection) u.openConnection();
            conn.setRequestMethod(method);
            conn.setConnectTimeout(3500);
            conn.setReadTimeout(4500);
            if (token != null && !token.isEmpty()) {
                conn.setRequestProperty("X-Elara-Token", token);
            }
            if (body != null) {
                conn.setDoOutput(true);
                conn.setRequestProperty("Content-Type", "application/json; charset=utf-8");
                byte[] out = body.getBytes(StandardCharsets.UTF_8);
                try (OutputStream os = conn.getOutputStream()) {
                    os.write(out);
                }
            }
            int code = conn.getResponseCode();
            if (code < 200 || code >= 300) {
                return null;
            }
            InputStream in = conn.getInputStream();
            ByteArrayOutputStream bos = new ByteArrayOutputStream();
            byte[] buf = new byte[4096];
            int n;
            while ((n = in.read(buf)) > 0 && bos.size() < 262144) {
                bos.write(buf, 0, n);
            }
            in.close();
            return new String(bos.toByteArray(), StandardCharsets.UTF_8);
        } catch (Exception ignored) {
            return null;
        } finally {
            if (conn != null) {
                conn.disconnect();
            }
        }
    }

    public JSONObject mediaControl(String command) {
        JSONObject res = new JSONObject();
        try {
            AudioManager am = (AudioManager) getSystemService(Context.AUDIO_SERVICE);
            if (am == null) {
                res.put("ok", false);
                res.put("message", "无法访问手机音频服务");
                return res;
            }
            String c = command == null ? "play_pause" : command.trim().toLowerCase(Locale.ROOT);
            if ("vol_up".equals(c)) {
                am.adjustStreamVolume(AudioManager.STREAM_MUSIC, AudioManager.ADJUST_RAISE, 0);
                res.put("ok", true);
                res.put("message", "已调高手机媒体音量");
                return res;
            }
            if ("vol_down".equals(c)) {
                am.adjustStreamVolume(AudioManager.STREAM_MUSIC, AudioManager.ADJUST_LOWER, 0);
                res.put("ok", true);
                res.put("message", "已调低手机媒体音量");
                return res;
            }
            int keyCode = KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE;
            String label = "播放/暂停";
            if ("next".equals(c)) {
                keyCode = KeyEvent.KEYCODE_MEDIA_NEXT;
                label = "下一首";
            } else if ("prev".equals(c) || "previous".equals(c)) {
                keyCode = KeyEvent.KEYCODE_MEDIA_PREVIOUS;
                label = "上一首";
            } else if ("pause".equals(c)) {
                keyCode = KeyEvent.KEYCODE_MEDIA_PAUSE;
                label = "暂停";
            } else if ("play".equals(c)) {
                keyCode = KeyEvent.KEYCODE_MEDIA_PLAY;
                label = "播放";
            }
            long now = SystemClock.uptimeMillis();
            am.dispatchMediaKeyEvent(new KeyEvent(now, now, KeyEvent.ACTION_DOWN, keyCode, 0));
            am.dispatchMediaKeyEvent(new KeyEvent(now, now + 25L, KeyEvent.ACTION_UP, keyCode, 0));
            res.put("ok", true);
            res.put("message", "已通过手机媒体键执行：" + label);
        } catch (Exception e) {
            try {
                res.put("ok", false);
                res.put("message", "媒体控制失败：" + e.getMessage());
            } catch (Exception ignored) {
            }
        }
        return res;
    }

    public JSONArray listApps(String query) {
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
        return arr;
    }

    public JSONObject launchApp(String queryOrPkg) {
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
                return res;
            }
            direct.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            startActivity(direct);
            res.put("ok", true);
            res.put("package", matchedPkg);
            res.put("message", "已在手机后台唤起并打开：" + matchedName + " (" + matchedPkg + ")");
        } catch (Exception e) {
            try {
                res.put("ok", false);
                res.put("message", "启动应用失败：" + e.getMessage());
            } catch (Exception ignored) {
            }
        }
        return res;
    }

    public JSONObject executeAction(JSONObject req) {
        JSONObject res = new JSONObject();
        try {
            String action = req.optString("action", "");
            switch (action) {
                case "list_apps": {
                    res.put("ok", true);
                    res.put("apps", listApps(req.optString("query", "")));
                    return res;
                }
                case "launch_app":
                    return launchApp(req.optString("target", ""));
                case "media_control":
                    return mediaControl(req.optString("command", "play_pause"));
                case "ui_tree": {
                    JSONObject tree = dumpUiTree(req.optInt("max_nodes", 90));
                    if (req.optBoolean("with_screenshot", false)) {
                        tree.put("jpeg_b64", captureScreenshotBase64());
                    }
                    return tree;
                }
                case "screenshot": {
                    String b64 = captureScreenshotBase64();
                    res.put("ok", !b64.isEmpty());
                    res.put("jpeg_b64", b64);
                    if (b64.isEmpty()) {
                        res.put("message", "截屏需要 Android 11+ 且已开启无障碍服务。");
                    }
                    return res;
                }
                case "tap": {
                    float x = (float) req.optDouble("x", 0);
                    float y = (float) req.optDouble("y", 0);
                    boolean ok = tap(x, y, 70L);
                    res.put("ok", ok);
                    res.put("message", ok
                            ? "已点击手机坐标 (" + Math.round(x) + ", " + Math.round(y) + ")"
                            : "点击手势派发失败");
                    return res;
                }
                case "long_press": {
                    float x = (float) req.optDouble("x", 0);
                    float y = (float) req.optDouble("y", 0);
                    long ms = req.optLong("duration_ms", 650L);
                    boolean ok = tap(x, y, ms);
                    res.put("ok", ok);
                    res.put("message", ok
                            ? "已长按手机坐标 (" + Math.round(x) + ", " + Math.round(y) + ")"
                            : "长按失败");
                    return res;
                }
                case "swipe": {
                    float x1 = (float) req.optDouble("x1", 0);
                    float y1 = (float) req.optDouble("y1", 0);
                    float x2 = (float) req.optDouble("x2", 0);
                    float y2 = (float) req.optDouble("y2", 0);
                    long ms = req.optLong("duration_ms", 320L);
                    boolean ok = swipe(x1, y1, x2, y2, ms);
                    res.put("ok", ok);
                    res.put("message", ok ? "已在手机屏幕完成滑动" : "滑动手势派发失败");
                    return res;
                }
                case "input_text": {
                    boolean ok = inputText(req.optString("text", ""));
                    res.put("ok", ok);
                    res.put("message", ok ? "已在手机输入框填入文本" : "未找到可编辑输入框");
                    return res;
                }
                case "global_key": {
                    String key = req.optString("key", "back");
                    boolean ok = performKey(key);
                    res.put("ok", ok);
                    res.put("message", ok ? "已触发手机系统键：" + key : "未知系统键：" + key);
                    return res;
                }
                default:
                    res.put("ok", false);
                    res.put("message", "不支持的手机动作：" + action);
                    return res;
            }
        } catch (Exception e) {
            try {
                res.put("ok", false);
                res.put("message", "后台操控异常：" + e.getMessage());
            } catch (Exception ignored) {
            }
            return res;
        }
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
