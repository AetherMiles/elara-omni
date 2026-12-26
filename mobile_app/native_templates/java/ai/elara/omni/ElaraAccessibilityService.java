package ai.elara.omni;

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
