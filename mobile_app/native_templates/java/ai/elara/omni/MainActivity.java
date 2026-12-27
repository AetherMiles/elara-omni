package ai.elara.omni;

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
import android.speech.tts.UtteranceProgressListener;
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
import java.net.Inet4Address;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.InterfaceAddress;
import java.net.NetworkInterface;
import java.net.Proxy;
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
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import org.json.JSONArray;
import org.json.JSONObject;

public class MainActivity extends BridgeActivity {
    private static final int REQ_CAMERA = 1001;
    private static final int REQ_AUDIO = 1002;
    private static final int REQ_SPEECH = 1003;
    private static final int DISCOVERY_PORT = 8769;
    private static final String NOTIF_CHANNEL_ID = "elara_omni_alerts";

    private final ExecutorService bgPool = Executors.newCachedThreadPool();
    private final ConcurrentHashMap<String, HttpURLConnection> activeStreams =
            new ConcurrentHashMap<>();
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
        for (HttpURLConnection c : activeStreams.values()) {
            try {
                c.disconnect();
            } catch (Exception ignored) {
            }
        }
        activeStreams.clear();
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
                    ttsEngine.setOnUtteranceProgressListener(new UtteranceProgressListener() {
                        @Override
                        public void onStart(String utteranceId) {
                        }

                        @Override
                        public void onDone(String utteranceId) {
                            evalJs("if(window.__elaraTtsDone)window.__elaraTtsDone();");
                        }

                        @Override
                        public void onError(String utteranceId) {
                            evalJs("if(window.__elaraTtsDone)window.__elaraTtsDone();");
                        }
                    });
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
            wv.addJavascriptInterface(new NativeStorageBridge(), "ElaraStorage");
            wv.addJavascriptInterface(new ReminderBridge(), "ElaraReminder");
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
            String[] parts = h.split("\\.");
            if (parts.length >= 2) {
                try {
                    int sec = Integer.parseInt(parts[1]);
                    return sec >= 16 && sec <= 31;
                } catch (NumberFormatException ignored) {
                }
            }
        }
        return false;
    }

    private static HttpURLConnection openLanAwareConnection(String rawUrl) throws Exception {
        URL u = new URL(rawUrl);
        if (isPrivateLanHost(u.getHost())) {
            return (HttpURLConnection) u.openConnection(Proxy.NO_PROXY);
        }
        return (HttpURLConnection) u.openConnection();
    }

    private List<String> buildApkDownloadCandidates(String rawUrl) {
        List<String> list = new ArrayList<>();
        if (rawUrl == null || rawUrl.trim().isEmpty()) {
            return list;
        }
        String u = rawUrl.trim();
        // Unwrap stale mirror wrappers if present to extract canonical GitHub URL
        String ghUrl = "";
        int ghIdx = u.indexOf("https://github.com/");
        if (ghIdx >= 0) {
            ghUrl = u.substring(ghIdx);
        }
        boolean isLan = u.startsWith("http://192.168.")
                || u.startsWith("http://10.")
                || u.startsWith("http://172.");
        if (isLan) {
            list.add(u);
        }
        if (!ghUrl.isEmpty()) {
            // Prioritize fast verified domestic mirrors first, then direct GitHub
            String[] mirrors = new String[]{
                "https://gh-proxy.com/",
                "https://hk.gh-proxy.com/",
                "https://v6.gh-proxy.com/",
            };
            for (String m : mirrors) {
                String cand = m + ghUrl;
                if (!list.contains(cand)) {
                    list.add(cand);
                }
            }
            if (!list.contains(ghUrl)) {
                list.add(ghUrl);
            }
        } else if (!list.contains(u)) {
            list.add(u);
        }
        return list;
    }

    private void downloadAndInstallApk(final String rawUrl) {
        new Thread(() -> {
            List<String> candidates = buildApkDownloadCandidates(rawUrl);
            if (candidates.isEmpty()) {
                pushApkProgress(-1, "安装包地址为空");
                return;
            }
            File tmp = new File(getCacheDir(), "elara_update.apk.part");
            File dest = new File(getCacheDir(), "elara_update.apk");
            String lastErr = "网络连接超时";
            for (int cIdx = 0; cIdx < candidates.size(); cIdx++) {
                String candUrl = candidates.get(cIdx);
                pushApkProgress(
                        2,
                        cIdx == 0
                                ? "正在连接高速通道下载安装包…"
                                : ("正在切换备用加速源 (" + (cIdx + 1) + "/" + candidates.size() + ")…")
                );
                HttpURLConnection conn = null;
                try {
                    String current = candUrl;
                    for (int hop = 0; hop < 6; hop++) {
                        conn = openLanAwareConnection(current);
                        conn.setConnectTimeout(10000);
                        conn.setReadTimeout(35000);
                        conn.setInstanceFollowRedirects(false);
                        conn.setRequestProperty("User-Agent", "ELARA-Omni-Android/0.29");
                        int code = conn.getResponseCode();
                        if (code == 301 || code == 302 || code == 303
                                || code == 307 || code == 308) {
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
                    boolean validPk = false;
                    try (InputStream in = conn.getInputStream();
                         FileOutputStream out = new FileOutputStream(tmp)) {
                        byte[] buf = new byte[32768];
                        int n;
                        while ((n = in.read(buf)) > 0) {
                            if (done == 0L && n >= 2) {
                                validPk = (buf[0] == 0x50 && buf[1] == 0x4B);
                            }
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
                    if (!validPk || done < 50000L) {
                        tmp.delete();
                        throw new RuntimeException("镜像返回内容非 APK 安装包");
                    }
                    if (dest.exists()) {
                        dest.delete();
                    }
                    if (!tmp.renameTo(dest)) {
                        throw new RuntimeException("保存安装包失败");
                    }
                    pushApkProgress(100, "下载完成，正在调起安装…");
                    launchApkInstaller(dest);
                    return;
                } catch (Exception e) {
                    tmp.delete();
                    lastErr = e.getMessage() != null ? e.getMessage() : e.getClass().getSimpleName();
                } finally {
                    if (conn != null) {
                        conn.disconnect();
                    }
                }
            }
            pushApkProgress(-1, "全部下载通道均失败：" + lastErr + "，正在尝试浏览器打开…");
            openExternalUrl(candidates.get(0));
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
        String clean = relPath == null ? "" : relPath.replace("\\", "/").trim();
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
        public void httpPostStreamAsync(
                final String reqId,
                final String rawUrl,
                final String headersJson,
                final String bodyText
        ) {
            bgPool.execute(() -> {
                HttpURLConnection conn = null;
                int status = 0;
                try {
                    conn = openLanAwareConnection(rawUrl.trim());
                    activeStreams.put(reqId, conn);
                    conn.setRequestMethod("POST");
                    conn.setConnectTimeout(15000);
                    conn.setReadTimeout(65000);
                    conn.setDoOutput(true);
                    conn.setRequestProperty("Content-Type", "application/json; charset=utf-8");
                    conn.setRequestProperty("Accept", "text/event-stream, application/json");
                    conn.setRequestProperty("User-Agent", "ELARA-Omni-Android/0.20");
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
                    status = conn.getResponseCode();
                    InputStream in = (status >= 200 && status < 400)
                            ? conn.getInputStream() : conn.getErrorStream();
                    if (status < 200 || status >= 300) {
                        ByteArrayOutputStream bos = new ByteArrayOutputStream();
                        if (in != null) {
                            byte[] buf = new byte[8192];
                            int n;
                            while ((n = in.read(buf)) > 0 && bos.size() < 65536) {
                                bos.write(buf, 0, n);
                            }
                            in.close();
                        }
                        String errBody = new String(bos.toByteArray(), StandardCharsets.UTF_8);
                        evalJs("if(window.__elaraNetStreamEnd)window.__elaraNetStreamEnd("
                                + JSONObject.quote(reqId) + ",false," + status + ","
                                + JSONObject.quote(errBody) + ");");
                        return;
                    }
                    if (in != null) {
                        try (BufferedReader br = new BufferedReader(
                                new InputStreamReader(in, StandardCharsets.UTF_8), 4096
                        )) {
                            String line;
                            while ((line = br.readLine()) != null) {
                                if (!activeStreams.containsKey(reqId)) {
                                    break;
                                }
                                if (line.isEmpty()) {
                                    continue;
                                }
                                evalJs("if(window.__elaraNetChunk)window.__elaraNetChunk("
                                        + JSONObject.quote(reqId) + ","
                                        + JSONObject.quote(line) + ");");
                            }
                        }
                    }
                    evalJs("if(window.__elaraNetStreamEnd)window.__elaraNetStreamEnd("
                            + JSONObject.quote(reqId) + ",true," + status + ",'');");
                } catch (Exception e) {
                    String em = e.getMessage() == null ? "stream_error" : e.getMessage();
                    evalJs("if(window.__elaraNetStreamEnd)window.__elaraNetStreamEnd("
                            + JSONObject.quote(reqId) + ",false," + status + ","
                            + JSONObject.quote(em) + ");");
                } finally {
                    HttpURLConnection c = activeStreams.remove(reqId);
                    if (c != null) {
                        try {
                            c.disconnect();
                        } catch (Exception ignored) {
                        }
                    } else if (conn != null) {
                        try {
                            conn.disconnect();
                        } catch (Exception ignored) {
                        }
                    }
                }
            });
        }

        @JavascriptInterface
        public void cancelStream(final String reqId) {
            if (reqId == null) {
                return;
            }
            HttpURLConnection c = activeStreams.remove(reqId);
            if (c != null) {
                bgPool.execute(() -> {
                    try {
                        c.disconnect();
                    } catch (Exception ignored) {
                    }
                });
            }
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
                    conn = openLanAwareConnection(current);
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
                conn = openLanAwareConnection(rawUrl.trim());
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
                        item.put("path", rel.replace("\\", "/"));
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
                            .replaceAll("[/\\\\:*?\"<>|]", "_");
                    if (safe.isEmpty()) {
                        safe = "elara_file.bin";
                    }
                    File dest = new File(dlDir, safe);
                    conn = openLanAwareConnection(rawUrl.trim());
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
        public boolean launchSystemVoiceIntent() {
            try {
                Intent intent = new Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH);
                intent.putExtra(
                        RecognizerIntent.EXTRA_LANGUAGE_MODEL,
                        RecognizerIntent.LANGUAGE_MODEL_FREE_FORM
                );
                intent.putExtra(RecognizerIntent.EXTRA_LANGUAGE, "zh-CN");
                intent.putExtra(RecognizerIntent.EXTRA_PROMPT, "请说话…");
                if (intent.resolveActivity(getPackageManager()) == null) {
                    return false;
                }
                runOnUiThread(() -> {
                    try {
                        startActivityForResult(intent, REQ_SPEECH);
                    } catch (Exception ignored) {
                    }
                });
                return true;
            } catch (Exception e) {
                return false;
            }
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
            // Fallback Tier 2 + 3 for Android 11+/MIUI/HyperOS hotspot (ap0/wlan1/swlan0)
            // where UDP 255.255.255.255 AND /proc/net/arp are both blocked by SELinux:
            // probe USB adb-reverse (127.0.0.1), ARP peers, AND fast 48-thread TCP :8765
            // sweep across all active private IPv4 /24 subnets using Proxy.NO_PROXY!
            if (found.length() == 0) {
                LinkedHashSet<String> quickIps = new LinkedHashSet<>();
                quickIps.add("127.0.0.1");
                try (BufferedReader br = new BufferedReader(
                        new InputStreamReader(
                                new FileInputStream("/proc/net/arp"), StandardCharsets.UTF_8
                        )
                )) {
                    String line;
                    while ((line = br.readLine()) != null) {
                        String[] cols = line.trim().split("\\s+");
                        if (cols.length >= 4 && cols[0].contains(".")
                                && !"00:00:00:00:00:00".equals(cols[3])
                                && !"IP".equals(cols[0])) {
                            quickIps.add(cols[0]);
                            if (quickIps.size() >= 24) {
                                break;
                            }
                        }
                    }
                } catch (Exception ignored) {
                }

                LinkedHashSet<String> sweepCandidates = new LinkedHashSet<>(quickIps);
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
                            int lastDot = myIp.lastIndexOf('.');
                            if (lastDot <= 0) {
                                continue;
                            }
                            String prefix = myIp.substring(0, lastDot + 1);
                            for (int hostNum = 1; hostNum <= 254; hostNum++) {
                                String candIp = prefix + hostNum;
                                if (!candIp.equals(myIp)) {
                                    sweepCandidates.add(candIp);
                                }
                            }
                        }
                    }
                } catch (Exception ignored) {
                }

                ExecutorService sweepPool = Executors.newFixedThreadPool(48);
                for (final String ip : sweepCandidates) {
                    sweepPool.execute(() -> {
                        if (!"127.0.0.1".equals(ip)) {
                            try (Socket tcp = new Socket()) {
                                tcp.connect(new InetSocketAddress(ip, 8765), 240);
                            } catch (Exception closed) {
                                return;
                            }
                        }
                        HttpURLConnection c = null;
                        try {
                            String urlStr = "http://" + ip + ":8765/api/health";
                            c = openLanAwareConnection(urlStr);
                            c.setConnectTimeout(450);
                            c.setReadTimeout(450);
                            if (c.getResponseCode() == 200) {
                                ByteArrayOutputStream bos = new ByteArrayOutputStream();
                                try (InputStream in = c.getInputStream()) {
                                    byte[] b = new byte[1024];
                                    int n;
                                    while ((n = in.read(b)) > 0) {
                                        bos.write(b, 0, n);
                                    }
                                }
                                JSONObject h = new JSONObject(
                                        new String(bos.toByteArray(), StandardCharsets.UTF_8)
                                );
                                if (h.optBoolean("ok", false)) {
                                    String lanUrl = "http://" + ip + ":8765";
                                    String label = "127.0.0.1".equals(ip)
                                            ? "USB 直连电脑 (127.0.0.1)"
                                            : ("电脑主机 (" + ip + ")");
                                    synchronized (seen) {
                                        if (seen.add(lanUrl)) {
                                            JSONObject item = new JSONObject();
                                            item.put("app", "elara-omni");
                                            item.put("host", label);
                                            item.put("lan_url", lanUrl);
                                            item.put("port", 8765);
                                            item.put("version", h.optString("version", ""));
                                            found.put(item);
                                        }
                                    }
                                }
                            }
                        } catch (Exception ignored) {
                        } finally {
                            if (c != null) {
                                c.disconnect();
                            }
                        }
                    });
                }
                sweepPool.shutdown();
                try {
                    sweepPool.awaitTermination(2400L, TimeUnit.MILLISECONDS);
                } catch (InterruptedException ignored) {
                }
                sweepPool.shutdownNow();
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
                                String hdr = "HTTP/1.1 200 OK\r\n"
                                        + "Content-Type: text/html; charset=utf-8\r\n"
                                        + "Content-Length: " + bodyBytes.length + "\r\n"
                                        + "Connection: close\r\n\r\n";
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
                ElaraPlanWidgetProvider.saveAndRefresh(
                        MainActivity.this, tasksJson, title, darkTheme
                );
                return true;
            } catch (Exception e) {
                return false;
            }
        }

        @JavascriptInterface
        public boolean syncTasksThemedJson(String tasksJson, String title, boolean dark) {
            try {
                ElaraPlanWidgetProvider.saveAndRefresh(MainActivity.this, tasksJson, title, dark);
                return true;
            } catch (Exception e) {
                return false;
            }
        }

        @JavascriptInterface
        public String consumeToggledIdsJson() {
            try {
                return ElaraPlanWidgetProvider.consumeToggledIdsJson(MainActivity.this);
            } catch (Exception e) {
                return "[]";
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

    private final class NativeStorageBridge {
        private File resolveDbFile(String key) throws Exception {
            File dir = new File(getFilesDir(), "elara_db");
            if (!dir.exists()) {
                dir.mkdirs();
            }
            String safe = (key == null ? "" : key).replaceAll("[^a-zA-Z0-9._-]", "_");
            if (safe.isEmpty() || safe.startsWith(".")) {
                safe = "item_" + Math.abs(safe.hashCode());
            }
            if (!safe.endsWith(".json")) {
                safe = safe + ".json";
            }
            return new File(dir, safe);
        }

        @JavascriptInterface
        public void readJsonAsync(final String reqId, final String key) {
            bgPool.execute(() -> {
                try {
                    File f = resolveDbFile(key);
                    if (!f.isFile()) {
                        evalJs("if(window.__elaraStorageCb)window.__elaraStorageCb("
                                + JSONObject.quote(reqId) + ",true,'');");
                        return;
                    }
                    ByteArrayOutputStream bos = new ByteArrayOutputStream();
                    try (FileInputStream fis = new FileInputStream(f)) {
                        byte[] buf = new byte[16384];
                        int n;
                        while ((n = fis.read(buf)) > 0) {
                            bos.write(buf, 0, n);
                        }
                    }
                    String text = new String(bos.toByteArray(), StandardCharsets.UTF_8);
                    evalJs("if(window.__elaraStorageCb)window.__elaraStorageCb("
                            + JSONObject.quote(reqId) + ",true,"
                            + JSONObject.quote(text) + ");");
                } catch (Exception e) {
                    evalJs("if(window.__elaraStorageCb)window.__elaraStorageCb("
                            + JSONObject.quote(reqId) + ",false,"
                            + JSONObject.quote(String.valueOf(e.getMessage())) + ");");
                }
            });
        }

        @JavascriptInterface
        public void writeJsonAsync(final String reqId, final String key, final String jsonText) {
            bgPool.execute(() -> {
                try {
                    File dst = resolveDbFile(key);
                    File tmp = new File(dst.getParentFile(), dst.getName() + ".tmp");
                    byte[] raw = (jsonText == null ? "" : jsonText)
                            .getBytes(StandardCharsets.UTF_8);
                    try (FileOutputStream fos = new FileOutputStream(tmp)) {
                        fos.write(raw);
                        fos.getFD().sync();
                    }
                    if (dst.exists()) {
                        dst.delete();
                    }
                    if (!tmp.renameTo(dst)) {
                        try (FileOutputStream fos = new FileOutputStream(dst)) {
                            fos.write(raw);
                        }
                        tmp.delete();
                    }
                    evalJs("if(window.__elaraStorageCb)window.__elaraStorageCb("
                            + JSONObject.quote(reqId) + ",true,'ok');");
                } catch (Exception e) {
                    evalJs("if(window.__elaraStorageCb)window.__elaraStorageCb("
                            + JSONObject.quote(reqId) + ",false,"
                            + JSONObject.quote(String.valueOf(e.getMessage())) + ");");
                }
            });
        }

        @JavascriptInterface
        public void deleteFileAsync(final String reqId, final String key) {
            bgPool.execute(() -> {
                try {
                    File dst = resolveDbFile(key);
                    if (dst.exists()) {
                        dst.delete();
                    }
                    evalJs("if(window.__elaraStorageCb)window.__elaraStorageCb("
                            + JSONObject.quote(reqId) + ",true,'ok');");
                } catch (Exception e) {
                    evalJs("if(window.__elaraStorageCb)window.__elaraStorageCb("
                            + JSONObject.quote(reqId) + ",false,"
                            + JSONObject.quote(String.valueOf(e.getMessage())) + ");");
                }
            });
        }
    }

    private final class ReminderBridge {
        @JavascriptInterface
        public String scheduleReminderJson(
                String id, long triggerAtMs, String title, String body
        ) {
            JSONObject obj = new JSONObject();
            try {
                boolean ok = ElaraReminderReceiver.schedule(
                        MainActivity.this, id, triggerAtMs, title, body
                );
                obj.put("ok", ok);
                obj.put("id", id == null ? "" : id);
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
        public boolean cancelReminder(String id) {
            try {
                ElaraReminderReceiver.cancel(MainActivity.this, id);
                return true;
            } catch (Exception e) {
                return false;
            }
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
        public void configurePcBridge(String origin, String token) {
            ElaraAccessibilityService.configurePcBridge(MainActivity.this, origin, token);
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
                if ("media_control".equals(action)) {
                    ElaraAccessibilityService svcMedia = ElaraAccessibilityService.getInstance();
                    if (svcMedia != null) {
                        return svcMedia.mediaControl(req.optString("command", "play_pause"))
                                .toString();
                    }
                    AudioManager am = (AudioManager) getSystemService(Context.AUDIO_SERVICE);
                    if (am != null) {
                        String cmd = req.optString("command", "play_pause")
                                .trim().toLowerCase(Locale.ROOT);
                        int kc = "next".equals(cmd) ? KeyEvent.KEYCODE_MEDIA_NEXT
                                : ("prev".equals(cmd) ? KeyEvent.KEYCODE_MEDIA_PREVIOUS
                                : KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE);
                        long now = SystemClock.uptimeMillis();
                        am.dispatchMediaKeyEvent(new KeyEvent(now, now, KeyEvent.ACTION_DOWN, kc, 0));
                        am.dispatchMediaKeyEvent(new KeyEvent(now, now + 25L, KeyEvent.ACTION_UP, kc, 0));
                        res.put("ok", true);
                        res.put("message", "已触发手机媒体键：" + cmd);
                        return res.toString();
                    }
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
