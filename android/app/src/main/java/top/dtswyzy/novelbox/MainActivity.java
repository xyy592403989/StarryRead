package top.dtswyzy.novelbox;

import android.annotation.SuppressLint;
import android.app.Activity;
import android.app.AlertDialog;
import android.app.PendingIntent;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.net.http.SslError;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.os.StatFs;
import android.speech.tts.TextToSpeech;
import android.speech.tts.UtteranceProgressListener;
import android.text.InputType;
import android.view.Gravity;
import android.view.KeyEvent;
import android.view.View;
import android.view.ViewGroup;
import android.webkit.JavascriptInterface;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.SslErrorHandler;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.TextView;

import androidx.core.content.FileProvider;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.ByteArrayInputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.security.MessageDigest;
import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.HttpURLConnection;
import java.net.InetAddress;
import java.net.SocketTimeoutException;
import java.net.URL;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Set;
import java.util.Locale;

public class MainActivity extends Activity {

    private static final String PREF = "novelbox";
    private static final String KEY_URL = "server_url";
    private static final String KEY_USER = "server_user";
    private static final String KEY_READER = "reader_prefs";
    private static final String KEY_SKIP_VER = "skip_version";
    // 不再内置固定服务器地址；首次启动进「连接飞牛」页，由用户自己填局域网/反代地址
    private static final String CONNECT_PAGE = "file:///android_asset/connect.html";
    private String pendingUser = "";
    private String pendingPass = "";

    private WebView web;
    private UiBridge uiBridge;
    private TtsBridge ttsBridge;
    private OfflineBridge offlineBridge;
    private boolean bridgesAttached = false;
    private SharedPreferences sp;
    private volatile boolean readerActive = false;
    private volatile boolean volumeTurn = true;

    // 连不上服务器时的兜底界面，避免外网打开白屏
    private LinearLayout errBox;
    private TextView errText;

    // 等用户去系统设置里打开「允许安装应用」后，回到前台自动续上更新
    private String pendingBase = "";
    private String pendingPath = "";
    private String pendingVer = "";
    private String pendingSha = "";

    private TextToSpeech tts;
    private boolean ttsReady = false;
    private boolean ttsSpeaking = false;
    private final List<String> ttsQueue = new ArrayList<>();
    private boolean lineMode = false;   // 逐句朗读模式：读完一句回调 JS 继续下一句
    private float ttsRate = 1.0f;       // 朗读语速 0.5–3.0，由页面「播放语速」控制
    private static final String TTS_CHANNEL = "noveltts";
    private static final int TTS_NOTI_ID = 7711;
    private android.media.session.MediaSession mediaSession = null;

    // 在线听书：用原生 MediaPlayer 播服务端 mp3，避免息屏后 WebView 被节流
    private android.media.MediaPlayer serverPlayer = null;
    private android.media.MediaPlayer serverNextPlayer = null;
    private String serverNextUrl = "";
    private boolean serverNextReady = false;
    private int serverGen = 0;
    private boolean serverFgRunning = false;

    /** 锁屏 / 通知栏：朗读时挂一个常驻通知 + MediaSession，息屏也能暂停继续 */
    private boolean isLocalAsset(String url) {
        return url != null && url.startsWith("file:///android_asset/");
    }

    private boolean isPrivateHost(String host) {
        if (host == null) return false;
        String h = host.toLowerCase(Locale.ROOT);
        if (h.equals("localhost") || h.equals("127.0.0.1") || h.equals("::1")) return true;
        if (h.startsWith("10.") || h.startsWith("192.168.")) return true;
        if (h.startsWith("172.")) {
            try {
                int n = Integer.parseInt(h.split("\\.")[1]);
                return n >= 16 && n <= 31;
            } catch (Exception ignored) { return false; }
        }
        return false;
    }

    private static String normalizeBase(String url) {
        if (url == null) return "";
        String u = url.trim();
        while (u.endsWith("/")) u = u.substring(0, u.length() - 1);
        return u;
    }

    private boolean isSameOrigin(String url) {
        String base = sp == null ? "" : sp.getString(KEY_URL, "");
        if (url == null || base == null || base.isEmpty()) return false;
        try {
            Uri a = Uri.parse(url), b = Uri.parse(base);
            return a.getHost() != null && a.getHost().equalsIgnoreCase(b.getHost())
                    && a.getPort() == b.getPort();
        } catch (Exception ignored) { return false; }
    }

    private boolean isAllowedWebUrl(String url) {
        if (url == null || url.isEmpty()) return false;
        String u = url.trim();
        if (u.equals("about:blank") || u.startsWith("file:///android_asset/")) return true;
        if (!(u.startsWith("http://") || u.startsWith("https://"))) return false;
        String base = sp == null ? "" : sp.getString(KEY_URL, "");
        if (base == null || base.isEmpty()) return true; // 首次从连接页进入服务器
        try {
            Uri a = Uri.parse(u), b = Uri.parse(base);
            String h1 = a.getHost(), h2 = b.getHost();
            int p1 = a.getPort(), p2 = b.getPort();
            return h1 != null && h2 != null && h1.equalsIgnoreCase(h2) && p1 == p2;
        } catch (Exception ignored) { return false; }
    }

    private void attachBridges() {
        if (bridgesAttached) return;
        try {
            if (ttsBridge == null) ttsBridge = new TtsBridge();
            if (offlineBridge == null) offlineBridge = new OfflineBridge();
            if (uiBridge == null) uiBridge = new UiBridge();
            web.addJavascriptInterface(ttsBridge, "AndroidTTS");
            web.addJavascriptInterface(offlineBridge, "AndroidStore");
            web.addJavascriptInterface(uiBridge, "UiNative");
            bridgesAttached = true;
        } catch (Exception ignored) { }
    }

    private void detachBridges() {
        if (!bridgesAttached) return;
        try {
            web.removeJavascriptInterface("AndroidTTS");
            web.removeJavascriptInterface("AndroidStore");
            web.removeJavascriptInterface("UiNative");
        } catch (Exception ignored) { }
        bridgesAttached = false;
    }

    private void initMediaSession() {
        try {
            if (Build.VERSION.SDK_INT >= 26) {
                android.app.NotificationChannel ch = new android.app.NotificationChannel(
                        TTS_CHANNEL, "听书播放", android.app.NotificationManager.IMPORTANCE_LOW);
                ch.setShowBadge(false);
                android.app.NotificationManager nm = (android.app.NotificationManager) getSystemService(NOTIFICATION_SERVICE);
                if (nm != null) nm.createNotificationChannel(ch);
            }
            mediaSession = new android.media.session.MediaSession(this, "noveltts");
            mediaSession.setCallback(new android.media.session.MediaSession.Callback() {
                @Override public void onPlay() { js("window.ttsResume&&window.ttsResume()"); }
                @Override public void onSkipToNext() { js("window.ttsNextLine&&window.ttsNextLine()"); }
                @Override public void onSkipToPrevious() { js("window.ttsPrevLine&&window.ttsPrevLine()"); }
                @Override public void onPause() { js("window.ttsPause&&window.ttsPause()"); }
                @Override public void onStop() { js("window.ttsStop&&window.ttsStop()"); }
            });
            mediaSession.setActive(true);
        } catch (Exception e) { mediaSession = null; }
    }

    private void js(final String code) {
        if (web == null) return;
        web.post(() -> { try { web.evaluateJavascript(code, null); } catch (Exception e) { } });
    }

    private void showTtsNoti(String text) {
        try {
            if (Build.VERSION.SDK_INT >= 33 && checkSelfPermission("android.permission.POST_NOTIFICATIONS")
                    != PackageManager.PERMISSION_GRANTED) return;
            android.app.Notification.Builder b = Build.VERSION.SDK_INT >= 26
                    ? new android.app.Notification.Builder(this, TTS_CHANNEL)
                    : new android.app.Notification.Builder(this);
            b.setSmallIcon(getApplicationInfo().icon)
                    .setContentTitle("星空书城 · 正在听书")
                    .setContentText(text == null ? "" : text)
                    .setOngoing(true).setOnlyAlertOnce(true).setShowWhen(false);
            Intent open = new Intent(this, MainActivity.class);
            b.setContentIntent(PendingIntent.getActivity(this, 0, open,
                    PendingIntent.FLAG_UPDATE_CURRENT | (Build.VERSION.SDK_INT >= 23 ? PendingIntent.FLAG_IMMUTABLE : 0)));
            android.app.NotificationManager nm = (android.app.NotificationManager) getSystemService(NOTIFICATION_SERVICE);
            if (nm != null) nm.notify(TTS_NOTI_ID, b.build());
            if (mediaSession != null) {
                mediaSession.setPlaybackState(new android.media.session.PlaybackState.Builder()
                        .setActions(android.media.session.PlaybackState.ACTION_PLAY
                                | android.media.session.PlaybackState.ACTION_PAUSE
                                | android.media.session.PlaybackState.ACTION_STOP
                                | android.media.session.PlaybackState.ACTION_SKIP_TO_NEXT
                                | android.media.session.PlaybackState.ACTION_SKIP_TO_PREVIOUS)
                        .setState(android.media.session.PlaybackState.STATE_PLAYING, 0, 1f).build());
            }
        } catch (Exception e) { }
    }

    private void hideTtsNoti() {
        try {
            android.app.NotificationManager nm = (android.app.NotificationManager) getSystemService(NOTIFICATION_SERVICE);
            if (nm != null) nm.cancel(TTS_NOTI_ID);
            if (mediaSession != null) {
                mediaSession.setPlaybackState(new android.media.session.PlaybackState.Builder()
                        .setState(android.media.session.PlaybackState.STATE_STOPPED, 0, 1f).build());
            }
        } catch (Exception e) { }
    }

    private void serverForeground(boolean on) {
        try {
            Intent i = new Intent(this, TtsForegroundService.class);
            if (on) {
                if (!serverFgRunning) {
                    if (Build.VERSION.SDK_INT >= 26) startForegroundService(i);
                    else startService(i);
                    serverFgRunning = true;
                }
            } else if (serverFgRunning) {
                stopService(i);
                serverFgRunning = false;
            }
        } catch (Exception ignored) {
        }
    }

    private void stopServerPlayer() {
        serverGen++;
        if (serverPlayer != null) {
            try { serverPlayer.setOnPreparedListener(null); } catch (Exception ignored) { }
            try { serverPlayer.setOnCompletionListener(null); } catch (Exception ignored) { }
            try { serverPlayer.setOnErrorListener(null); } catch (Exception ignored) { }
            try { if (serverPlayer.isPlaying()) serverPlayer.stop(); } catch (Exception ignored) { }
            try { serverPlayer.release(); } catch (Exception ignored) { }
            serverPlayer = null;
        }
    }

    private void releaseServerNext() {
        serverNextReady = false;
        serverNextUrl = "";
        if (serverNextPlayer != null) {
            try { serverNextPlayer.setOnPreparedListener(null); } catch (Exception ignored) { }
            try { serverNextPlayer.setOnErrorListener(null); } catch (Exception ignored) { }
            try { serverNextPlayer.release(); } catch (Exception ignored) { }
            serverNextPlayer = null;
        }
    }

    private void preloadServerUrl(final String url) {
        if (url == null || url.isEmpty()) return;
        runOnUiThread(() -> {
            if (url.equals(serverNextUrl) && serverNextPlayer != null) return;
            releaseServerNext();
            try {
                final android.media.MediaPlayer p = new android.media.MediaPlayer();
                serverNextPlayer = p;
                serverNextUrl = url;
                serverNextReady = false;
                p.setAudioAttributes(new android.media.AudioAttributes.Builder()
                        .setUsage(android.media.AudioAttributes.USAGE_MEDIA)
                        .setContentType(android.media.AudioAttributes.CONTENT_TYPE_SPEECH)
                        .build());
                p.setWakeMode(this, android.os.PowerManager.PARTIAL_WAKE_LOCK);
                p.setOnPreparedListener(mp -> {
                    if (serverNextPlayer == mp) serverNextReady = true;
                });
                p.setOnErrorListener((mp, what, extra) -> {
                    if (serverNextPlayer == mp) releaseServerNext();
                    return true;
                });
                p.setDataSource(url);
                p.prepareAsync();
            } catch (Exception e) {
                releaseServerNext();
            }
        });
    }

    private void serverStop() {
        stopServerPlayer();
        releaseServerNext();
        keepAwake(false);
        hideTtsNoti();
        serverForeground(false);
    }

    private void applyServerRate(android.media.MediaPlayer p, float rate) {
        if (Build.VERSION.SDK_INT < 23 || p == null) return;
        try {
            p.setPlaybackParams(new android.media.PlaybackParams().setSpeed(
                    Math.max(0.5f, Math.min(3f, rate))));
        } catch (Exception ignored) {
        }
    }

    private void playServerUrl(final String url, final float rate, final String label) {
        if (url == null || url.isEmpty()) return;
        runOnUiThread(() -> {
            try {
                stopServerPlayer();
                final int gen = serverGen;
                keepAwake(true);
                serverForeground(true);
                showTtsNoti(label);

                boolean prepped = false, reused = false;
                android.media.MediaPlayer p;
                if (serverNextPlayer != null && url.equals(serverNextUrl)) {
                    p = serverNextPlayer;
                    prepped = serverNextReady;
                    reused = true;
                    serverNextPlayer = null;
                    serverNextUrl = "";
                    serverNextReady = false;
                } else {
                    p = new android.media.MediaPlayer();
                    p.setAudioAttributes(new android.media.AudioAttributes.Builder()
                            .setUsage(android.media.AudioAttributes.USAGE_MEDIA)
                            .setContentType(android.media.AudioAttributes.CONTENT_TYPE_SPEECH)
                            .build());
                    p.setWakeMode(this, android.os.PowerManager.PARTIAL_WAKE_LOCK);
                }
                serverPlayer = p;
                p.setOnPreparedListener(mp -> {
                    if (gen != serverGen) return;
                    try {
                        mp.start();
                        applyServerRate(mp, rate);
                    } catch (Exception e) {
                        if (gen == serverGen) js("window.__ttsLineError&&window.__ttsLineError()");
                    }
                });
                p.setOnCompletionListener(mp -> {
                    if (gen != serverGen) return;
                    try { mp.release(); } catch (Exception ignored) { }
                    if (serverPlayer == mp) serverPlayer = null;
                    js("window.__ttsLineDone&&window.__ttsLineDone()");
                });
                p.setOnErrorListener((mp, what, extra) -> {
                    if (gen == serverGen) {
                        try { mp.release(); } catch (Exception ignored) { }
                        if (serverPlayer == mp) serverPlayer = null;
                        js("window.__ttsLineError&&window.__ttsLineError()");
                    }
                    return true;
                });
                if (prepped) {
                    p.start();
                    applyServerRate(p, rate);
                } else if (!reused) {
                    p.setDataSource(url);
                    p.prepareAsync();
                }
            } catch (Exception e) {
                stopServerPlayer();
                js("window.__ttsLineError&&window.__ttsLineError()");
            }
        });
    }

    @SuppressLint("SetJavaScriptEnabled")
    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        sp = getSharedPreferences(PREF, MODE_PRIVATE);

        FrameLayout root = new FrameLayout(this);
        web = new WebView(this);
        root.addView(web, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));

        // 连接失败兜底页（不在局域网、反代没通时不再白屏）
        errBox = new LinearLayout(this);
        errBox.setOrientation(LinearLayout.VERTICAL);
        errBox.setGravity(Gravity.CENTER);
        int epad = (int) (24 * getResources().getDisplayMetrics().density);
        errBox.setPadding(epad, epad, epad, epad);
        errBox.setBackgroundColor(0xFFF7F7F7);
        errBox.setVisibility(View.GONE);

        errText = new TextView(this);
        errText.setTextSize(14);
        errText.setTextColor(0xFF333333);
        errText.setPadding(0, 0, 0, epad);
        errBox.addView(errText);

        Button btnRetry = new Button(this);
        btnRetry.setText("重新连接");
        btnRetry.setOnClickListener(v -> reloadCurrent());
        errBox.addView(btnRetry);

        Button btnOffline = new Button(this);
        btnOffline.setText("进入离线书库");
        btnOffline.setOnClickListener(v -> loadOfflinePage());
        errBox.addView(btnOffline);

        Button btnServer = new Button(this);
        btnServer.setText("修改服务器地址");
        btnServer.setOnClickListener(v -> showServerDialog());
        errBox.addView(btnServer);

        root.addView(errBox, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));

        setContentView(root);

        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setDatabaseEnabled(true);
        s.setLoadWithOverviewMode(true);
        s.setUseWideViewPort(true);
        s.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        s.setAllowFileAccessFromFileURLs(false);
        s.setAllowUniversalAccessFromFileURLs(false);
        s.setCacheMode(WebSettings.LOAD_DEFAULT);
        // 听书在线朗读是连续播放，必须允许无需手势自动播放
        s.setMediaPlaybackRequiresUserGesture(false);

        // 冷启动去掉白闪：WebView 底色跟随页面浅灰底
        try { web.setBackgroundColor(android.graphics.Color.parseColor("#F6F7F9")); } catch (Exception ignore) { }
        web.setOverScrollMode(android.view.View.OVER_SCROLL_NEVER);
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                String url = request == null || request.getUrl() == null ? "" : request.getUrl().toString();
                if (isAllowedWebUrl(url)) return false;
                openUrl(url);
                return true;
            }

            @Override
            public boolean shouldOverrideUrlLoading(WebView view, String url) {
                if (isAllowedWebUrl(url)) return false;
                openUrl(url);
                return true;
            }

            @Override
            public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest request) {
                try {
                    String url = request == null || request.getUrl() == null ? "" : request.getUrl().toString();
                    if (url.startsWith("http://") && !isPrivateHost(Uri.parse(url).getHost())
                            && !isSameOrigin(url)) {
                        return new WebResourceResponse("text/plain", "utf-8",
                                new ByteArrayInputStream("只允许局域网 HTTP 或用户配置的服务器地址；公网资源请使用 HTTPS".getBytes("UTF-8")));
                    }
                } catch (Exception ignored) { }
                return null;
            }

            @Override
            public void onPageStarted(WebView view, String url, android.graphics.Bitmap favicon) {
                hideError();
                boolean allowed = isAllowedWebUrl(url);
                if (allowed) attachBridges(); else detachBridges();
                // 首次从连接页进入服务器时补存地址；外链不会进入这里
                try {
                    if (allowed && url != null && (url.startsWith("http://") || url.startsWith("https://"))) {
                        String old = sp.getString(KEY_URL, "");
                        String normalized = normalizeBase(url);
                        if (old == null || old.isEmpty()) sp.edit().putString(KEY_URL, normalized).apply();
                    }
                } catch (Exception ignored) { }
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (request != null && request.isForMainFrame()) {
                    String target = request.getUrl() == null ? "" : request.getUrl().toString();
                    String desc = error == null ? "" : String.valueOf(error.getDescription());
                    // 不再静默跳离线页：先把真实地址和错误原因显示出来，用户可重试/改地址/主动进离线书库
                    showError(target, desc);
                }
            }

            @SuppressWarnings("deprecation")
            @Override
            public void onReceivedError(WebView view, int errorCode, String description, String failingUrl) {
                if (Build.VERSION.SDK_INT < 23 && failingUrl != null && !failingUrl.startsWith("file://")) {
                    loadOfflinePage();
                }
            }

            @Override
            public void onReceivedSslError(WebView view, SslErrorHandler handler, SslError error) {
                // 不再无条件 proceed：证书错误一律中止，避免中间人读取登录密码/token
                handler.cancel();
                runOnUiThread(() -> android.widget.Toast.makeText(MainActivity.this,
                        "服务器证书校验失败，请检查 HTTPS 配置或安装受信任证书", android.widget.Toast.LENGTH_LONG).show());
            }
        });

        web.setWebChromeClient(new WebChromeClient() {
            @Override
            public void onReceivedTitle(WebView view, String title) {
                if (title != null && !title.isEmpty()) setTitle(title);
            }
        });

        web.setLongClickable(false);
        web.setHapticFeedbackEnabled(false);
        // 彻底屏蔽长按弹出的系统文本菜单（复制/分享/全选/朗读）
        web.setOnLongClickListener(v -> {
            web.clearFocus();
            try {
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.KITKAT) {
                    web.evaluateJavascript("try{document.getSelection&&document.getSelection().removeAllRanges();}catch(e){}", null);
                }
            } catch (Throwable ignored) { }
            return true;
        });
        web.setHapticFeedbackEnabled(false);
        uiBridge = new UiBridge();
        verifyPendingUpdate();

        initMediaSession();
        initTts();
        sp.edit().remove(KEY_SKIP_VER).apply();

        // 首次安装不写死地址：先让用户填局域网 IP 或自己的反代域名
        attachBridges();
        String url = sp.getString(KEY_URL, "");
        if (url == null || url.isEmpty()) {
            web.loadUrl(CONNECT_PAGE);
        } else {
            web.loadUrl(url);
            checkUpdate(url);
        }
    }

    // ---------- 版本检查 ----------
    private void checkUpdate(final String base) {
        checkUpdate(base, false);
    }

    private void checkUpdate(final String base, final boolean manual) {
        final String baseUrl = normalizeBase(base);
        if (baseUrl.isEmpty()) {
            if (manual) runOnUiThread(() -> android.widget.Toast.makeText(this, "请先填写服务器地址", android.widget.Toast.LENGTH_SHORT).show());
            return;
        }
        if (manual) runOnUiThread(() -> android.widget.Toast.makeText(this, "正在检查更新…", android.widget.Toast.LENGTH_SHORT).show());
        new Thread(() -> {
            try {
                HttpURLConnection conn = (HttpURLConnection) new URL(baseUrl + "/api/app/version").openConnection();
                conn.setConnectTimeout(6000);
                conn.setReadTimeout(6000);
                conn.setRequestProperty("Accept", "application/json");
                int code = conn.getResponseCode();
                if (code < 200 || code >= 300) {
                    if (manual) {
                        final int c = code;
                        runOnUiThread(() -> android.widget.Toast.makeText(this,
                                "检查更新失败：服务器返回 HTTP " + c, android.widget.Toast.LENGTH_LONG).show());
                    }
                    conn.disconnect();
                    return;
                }
                BufferedReader br = new BufferedReader(new InputStreamReader(conn.getInputStream(), "UTF-8"));
                StringBuilder sb = new StringBuilder();
                String line;
                while ((line = br.readLine()) != null) sb.append(line);
                br.close();
                conn.disconnect();
                JSONObject o = new JSONObject(sb.toString());
                final String ver = o.optString("version", "");
                final String page = o.optString("apk_page", "");
                final String apkPath = o.optString("apk_url", "");
                final String apkVer = o.optString("apk_version", "");
                final String notes = o.optString("notes", "");
                final boolean force = o.optInt("force", 0) == 1;
                final int apkSize = o.optInt("apk_size", 0);
                final String apkSha = o.optString("apk_sha256", "");
                if (ver.isEmpty()) {
                    if (manual) runOnUiThread(() -> android.widget.Toast.makeText(this,
                            "检查更新失败：服务端没有返回版本信息", android.widget.Toast.LENGTH_LONG).show());
                    return;
                }
                if (compareVersion(ver, BuildConfigVersion()) <= 0) {
                    if (manual) runOnUiThread(() -> android.widget.Toast.makeText(this,
                            "当前已是最新版本（" + BuildConfigVersion() + "）", android.widget.Toast.LENGTH_LONG).show());
                    return;
                }
                StringBuilder msg = new StringBuilder();
                if (!notes.isEmpty()) msg.append(notes).append("\n\n");
                msg.append("当前版本 ").append(BuildConfigVersion()).append(" → 新版本 ").append(ver);
                if (apkSize > 0) msg.append("（").append(apkSize / 1024).append(" KB）");
                if (force) msg.append("\n本次为强制更新。");
                runOnUiThread(() -> {
                    AlertDialog.Builder b = new AlertDialog.Builder(MainActivity.this)
                            .setTitle("发现新版本 " + ver)
                            .setMessage(msg.toString())
                            .setCancelable(!force)
                            .setPositiveButton("立即更新", (d, w) -> {
                                if (!apkPath.isEmpty()) startInAppUpdate(base, apkPath, apkVer.isEmpty() ? ver : apkVer, apkSha);
                                else openUrl(page);
                            });
                    if (!force) b.setNegativeButton("以后再说", (d, w) -> { });
                    b.show();
                });
            } catch (Exception e) {
                final String err = e.getClass().getSimpleName();
                if (manual) runOnUiThread(() -> android.widget.Toast.makeText(this,
                        "检查更新失败：" + err + "，请确认服务器地址可访问", android.widget.Toast.LENGTH_LONG).show());
            }
        }).start();
    }

    private void openUrl(String url) {
        try {
            if (!url.isEmpty()) startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(url)));
        } catch (Exception ignored) {
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (!pendingPath.isEmpty() && Build.VERSION.SDK_INT >= 26 && getPackageManager().canRequestPackageInstalls()) {
            String base = pendingBase, path = pendingPath, ver = pendingVer, sha = pendingSha;
            pendingBase = pendingPath = pendingVer = pendingSha = "";
            startInAppUpdate(base, path, ver, sha);
        }
    }

    /** 应用内下载 APK 并直接拉起系统安装器（签名一致就是覆盖升级，不会再提示冲突） */
    private void startInAppUpdate(final String base, final String path, final String ver, final String sha) {
        if (Build.VERSION.SDK_INT >= 26 && !getPackageManager().canRequestPackageInstalls()) {
            pendingBase = base;
            pendingPath = path;
            pendingVer = ver;
            pendingSha = sha;
            new AlertDialog.Builder(this)
                    .setTitle("需要允许安装应用")
                    .setMessage("系统要求先允许「星空书城」安装应用，打开开关回来后会自动继续下载安装。")
                    .setPositiveButton("去设置", (d, w) -> {
                        try {
                            startActivity(new Intent(android.provider.Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                                    Uri.parse("package:" + getPackageName())));
                        } catch (Exception ignored) {
                        }
                    })
                    .setNegativeButton("取消", (d, w) -> {
                        pendingBase = pendingPath = pendingVer = pendingSha = "";
                    })
                    .show();
            return;
        }
        final ProgressBar bar = new ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal);
        bar.setMax(100);
        final AlertDialog dlg = new AlertDialog.Builder(this)
                .setTitle("正在下载 " + ver)
                .setView(bar)
                .setCancelable(false)
                .setNegativeButton("取消", (d, w) -> { })
                .show();
        final String url = path.startsWith("http") ? path : (normalizeBase(base) + path);
        new Thread(() -> {
            File outFile = new File(getCacheDir(), "updates/StarryRead-" + ver + ".apk");
            File partFile = new File(outFile.getAbsolutePath() + ".part");
            try {
                outFile.getParentFile().mkdirs();
                long existing = partFile.exists() ? partFile.length() : 0;
                HttpURLConnection conn = (HttpURLConnection) new URL(url).openConnection();
                conn.setConnectTimeout(15000);
                conn.setReadTimeout(60000);
                conn.setRequestProperty("Accept-Encoding", "identity");
                if (existing > 0) conn.setRequestProperty("Range", "bytes=" + existing + "-");
                int code = conn.getResponseCode();
                if (code == 416) {
                    partFile.delete();
                    throw new Exception("断点已失效，请重新下载");
                }
                boolean append = existing > 0 && code == 206;
                if (!append) {
                    existing = 0;
                    if (partFile.exists() && !partFile.delete()) throw new Exception("无法清理旧下载临时文件");
                }
                if (code != 200 && code != 206) throw new Exception("服务器不支持断点续传：" + code);
                long total = existing + conn.getContentLength();
                InputStream in = conn.getInputStream();
                FileOutputStream fos = new FileOutputStream(partFile, append);
                byte[] buf = new byte[8192];
                long done = existing;
                int n;
                while ((n = in.read(buf)) > 0) {
                    fos.write(buf, 0, n);
                    done += n;
                    if (total > 0) {
                        final int pct = (int) (done * 100 / total);
                        runOnUiThread(() -> bar.setProgress(pct));
                    }
                }
                fos.close();
                in.close();
                conn.disconnect();
                if (total > 0 && partFile.length() != total) throw new Exception("下载不完整，请重试");
                if (sha != null && !sha.isEmpty()) {
                    String local = sha256(partFile);
                    if (!local.equalsIgnoreCase(sha)) {
                        partFile.delete();
                        throw new Exception("安装包校验失败，已清理临时文件，请重新下载");
                    }
                }
                if (outFile.exists()) outFile.delete();
                if (!partFile.renameTo(outFile)) throw new Exception("保存安装包失败");
                runOnUiThread(() -> {
                    dlg.dismiss();
                    installApk(outFile, ver);
                });
            } catch (Exception e) {
                long kept = partFile.exists() ? partFile.length() : 0;
                runOnUiThread(() -> {
                    dlg.dismiss();
                    new AlertDialog.Builder(MainActivity.this)
                            .setTitle("下载失败")
                            .setMessage("网络中断或下载超时。\n" + (kept > 0 ? "已保留 " + (kept / 1024) + " KB，重试会从断点继续。" : "可以重试，或改用浏览器打开发布页手动下载。"))
                            .setPositiveButton("重试", (d, w) -> startInAppUpdate(base, path, ver, sha))
                            .setNegativeButton("浏览器下载", (d, w) -> openUrl("https://github.com/xyy592403989/StarryRead/releases/latest"))
                            .show();
                });
            }
        }).start();
    }

    private String sha256(File f) throws Exception {
        MessageDigest md = MessageDigest.getInstance("SHA-256");
        InputStream in = new java.io.FileInputStream(f);
        byte[] buf = new byte[8192];
        int n;
        while ((n = in.read(buf)) > 0) md.update(buf, 0, n);
        in.close();
        byte[] out = md.digest();
        StringBuilder sb = new StringBuilder();
        for (byte b : out) sb.append(String.format("%02x", b));
        return sb.toString();
    }

    private void installApk(File apk, String ver) {
        try {
            PackageManager pm = getPackageManager();
            PackageInfo mine = pm.getPackageInfo(getPackageName(), PackageManager.GET_SIGNATURES);
            PackageInfo other = pm.getPackageArchiveInfo(apk.getAbsolutePath(), PackageManager.GET_SIGNATURES);
            String a = mine.signatures != null && mine.signatures.length > 0 ? mine.signatures[0].toCharsString() : "";
            String b = other != null && other.signatures != null && other.signatures.length > 0
                    ? other.signatures[0].toCharsString() : "";
            String otherVer = other == null ? "" : String.valueOf(other.versionName);
            if (!otherVer.isEmpty() && compareVersion(otherVer, ver) < 0) {
                new AlertDialog.Builder(this)
                        .setTitle("安装包版本不对")
                        .setMessage("下载到的安装包是 " + otherVer + "，比要更新的 " + ver + " 旧，没有继续安装。\n"
                                + "点「重新下载」再试一次；还是不对就用浏览器打开发布页手动装。")
                        .setPositiveButton("重新下载", (d, w) -> {
                            String base = sp.getString(KEY_URL, "");
                            if (!base.isEmpty()) checkUpdate(base);
                        })
                        .setNegativeButton("取消", null)
                        .show();
                return;
            }
            if (b.isEmpty() || !a.equals(b)) {
                new AlertDialog.Builder(this)
                        .setTitle("手机里是旧签名版本，需卸载一次")
                        .setMessage("安卓不允许不同签名的应用互相覆盖，这是系统规则，不是应用本身的问题。\n"
                                + "点「卸载旧版」后，用浏览器打开 GitHub 发布页装一次新版；从这版起签名就固定了，以后更新都能直接覆盖安装，不用再卸载。")
                        .setPositiveButton("卸载旧版", (d, w) -> {
                            try {
                                startActivity(new Intent(Intent.ACTION_DELETE, Uri.parse("package:" + getPackageName())));
                            } catch (Exception ignored) {
                            }
                        })
                        .setNegativeButton("取消", null)
                        .show();
                return;
            }
            sp.edit().putString("pending_ver", ver).apply();
            Uri uri = FileProvider.getUriForFile(this, getPackageName() + ".fileprovider", apk);
            Intent it = new Intent(Intent.ACTION_VIEW)
                    .setDataAndType(uri, "application/vnd.android.package-archive")
                    .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_ACTIVITY_NEW_TASK);
            startActivity(it);
        } catch (Exception e) {
            toastNative("安装失败：" + e.getMessage());
        }
    }

    /** 服务器连不上时切到 APK 内置的离线页面（可读已下载的书） */
    private void loadOfflinePage() {
        runOnUiThread(() -> {
            try {
                hideError();
                web.loadUrl("file:///android_asset/web/offline.html");
            } catch (Exception ignored) {
            }
        });
    }

    /** 离线书库：下载的整本书存在 APP 私有目录，网页跑在 file:// 下也能读 */
    private class OfflineBridge {
        private File dir() {
            File d = new File(getFilesDir(), "offline");
            if (!d.exists()) d.mkdirs();
            return d;
        }

        private String safeId(String id) {
            return String.valueOf(id).replaceAll("[^0-9]", "");
        }

        @JavascriptInterface
        public boolean saveBook(String json) {
            try {
                JSONObject o = new JSONObject(json);
                String id = safeId(o.optString("bookId", ""));
                if (id.isEmpty()) return false;
                File f = new File(dir(), id + ".json");
                FileOutputStream fos = new FileOutputStream(f);
                fos.write(json.getBytes("UTF-8"));
                fos.close();
                return true;
            } catch (Exception e) {
                return false;
            }
        }

        @JavascriptInterface
        public String getBook(String id) {
            try {
                File f = new File(dir(), safeId(id) + ".json");
                if (!f.exists()) return "";
                byte[] b = new byte[(int) f.length()];
                java.io.FileInputStream in = new java.io.FileInputStream(f);
                in.read(b);
                in.close();
                return new String(b, "UTF-8");
            } catch (Exception e) {
                return "";
            }
        }

        @JavascriptInterface
        public String listBooks() {
            JSONArray arr = new JSONArray();
            File[] fs = dir().listFiles();
            if (fs == null) return "[]";
            for (File f : fs) {
                if (!f.getName().endsWith(".json")) continue;
                try {
                    byte[] b = new byte[(int) f.length()];
                    java.io.FileInputStream in = new java.io.FileInputStream(f);
                    in.read(b);
                    in.close();
                    JSONObject o = new JSONObject(new String(b, "UTF-8"));
                    JSONObject item = new JSONObject();
                    item.put("bookId", o.optString("bookId", ""));
                    item.put("title", o.optString("title", ""));
                    item.put("author", o.optString("author", ""));
                    item.put("n", o.optJSONArray("chapters") == null ? 0 : o.optJSONArray("chapters").length());
                    item.put("size", f.length());
                    arr.put(item);
                } catch (Exception ignored) { }
            }
            return arr.toString();
        }

        @JavascriptInterface
        public boolean hasBook(String id) {
            return new File(dir(), safeId(id) + ".json").exists();
        }

        @JavascriptInterface
        public boolean delBook(String id) {
            try { return new File(dir(), safeId(id) + ".json").delete(); } catch (Exception e) { return false; }
        }
    }

    /** 装完回来核对版本：装上了就提示成功，没装上就告诉用户被系统拦了 */
    private void verifyPendingUpdate() {
        final String expect = sp.getString("pending_ver", "");
        if (expect.isEmpty()) return;
        sp.edit().remove("pending_ver").apply();
        final String now = BuildConfig.VERSION_NAME;
        final boolean ok = compareVersion(now, expect) >= 0;
        new android.os.Handler(android.os.Looper.getMainLooper()).postDelayed(() -> {
            if (ok) {
                toastNative("已更新到 " + now);
                return;
            }
            new AlertDialog.Builder(MainActivity.this)
                    .setTitle("上次更新没装上")
                    .setMessage("系统拦住了安装，当前仍是 " + now + "，目标是 " + expect + "。\n"
                            + "请允许「星空书城」安装应用后重试；也可以直接用浏览器下载安装包手动装，同签名会直接覆盖，书架和账号都在。")
                    .setPositiveButton("允许安装应用", (d, w) -> {
                        try {
                            startActivity(new Intent(android.provider.Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                                    Uri.parse("package:" + getPackageName())));
                        } catch (Exception ignored) {
                        }
                    })
                    .setNegativeButton("知道了", null)
                    .show();
        }, 1200);
    }

    private void toastNative(String msg) {
        runOnUiThread(() -> android.widget.Toast.makeText(this, msg, android.widget.Toast.LENGTH_LONG).show());
    }

    private String BuildConfigVersion() {
        return BuildConfig.VERSION_NAME;
    }

    private static int compareVersion(String a, String b) {
        String[] x = a.split("\\.");
        String[] y = b.split("\\.");
        for (int i = 0; i < Math.max(x.length, y.length); i++) {
            int xi = i < x.length ? parseInt(x[i]) : 0;
            int yi = i < y.length ? parseInt(y[i]) : 0;
            if (xi != yi) return xi > yi ? 1 : -1;
        }
        return 0;
    }

    private static int parseInt(String s) {
        try {
            return Integer.parseInt(s.replaceAll("[^0-9]", ""));
        } catch (Exception e) {
            return 0;
        }
    }

    // ---------- TTS ----------
    private void initTts() {
        tts = new TextToSpeech(this, status -> {
            if (status != TextToSpeech.SUCCESS) {
                ttsReady = false;
                return;
            }
            int res = tts.setLanguage(Locale.SIMPLIFIED_CHINESE);
            if (res == TextToSpeech.LANG_MISSING_DATA || res == TextToSpeech.LANG_NOT_SUPPORTED) {
                res = tts.setLanguage(Locale.CHINESE);
            }
            ttsReady = res != TextToSpeech.LANG_MISSING_DATA && res != TextToSpeech.LANG_NOT_SUPPORTED;
            tts.setSpeechRate(ttsRate);
            try {
                tts.setAudioAttributes(new android.media.AudioAttributes.Builder()
                        .setUsage(android.media.AudioAttributes.USAGE_MEDIA)
                        .setContentType(android.media.AudioAttributes.CONTENT_TYPE_SPEECH).build());
            } catch (Exception e) { }
            // 引擎初始化后立刻预热一次，避免第一次点「听书」等 1~2 秒
            web.postDelayed(this::ttsWarmup, 400);
            tts.setOnUtteranceProgressListener(new UtteranceProgressListener() {
                @Override
                public void onStart(String utteranceId) { }

                @Override
                public void onDone(String utteranceId) {
                    onUtterEnd(utteranceId);
                }

                @Override
                public void onError(String utteranceId) {
                    onUtterEnd(utteranceId);
                }
            });
        });
    }

    private void onUtterEnd(String id) {
        if (id == null) return;
        if (id.startsWith("line")) {
            web.post(() -> web.evaluateJavascript("window.__ttsLineDone&&window.__ttsLineDone()", null));
        } else if (id.startsWith("novel")) {
            ttsNext();
        }
    }

    private android.os.PowerManager.WakeLock ttsLock = null;

    private void keepAwake(boolean on) {
        try {
            if (on) {
                if (ttsLock == null) {
                    android.os.PowerManager pm = (android.os.PowerManager) getSystemService(POWER_SERVICE);
                    ttsLock = pm.newWakeLock(android.os.PowerManager.PARTIAL_WAKE_LOCK, "novelbox:tts");
                    ttsLock.setReferenceCounted(false);
                }
                if (!ttsLock.isHeld()) ttsLock.acquire(2 * 60 * 60 * 1000L);
            } else if (ttsLock != null && ttsLock.isHeld()) {
                ttsLock.release();
            }
        } catch (Exception e) { }
    }

    private void ttsWarmup() {
        if (!ttsReady || tts == null) return;
        runOnUiThread(() -> {
            try {
                if (ttsQueue.isEmpty() && !ttsSpeaking) {
                    Bundle p = new Bundle();
                    p.putString(TextToSpeech.Engine.KEY_PARAM_UTTERANCE_ID, "warm");
                    tts.speak("\u200B", TextToSpeech.QUEUE_FLUSH, p, "warm");
                }
            } catch (Exception e) { }
        });
    }

    private void ttsStart(final String text) {
        if (!ttsReady || tts == null) return;
        keepAwake(true);
        showTtsNoti(text);
        runOnUiThread(() -> {
            tts.stop();
            ttsQueue.clear();
            lineMode = false;
            String norm = text == null ? "" : text.replace('\n', ' ').replace('\r', ' ');
            for (int i = 0; i < norm.length(); i += 45) {
                ttsQueue.add(norm.substring(i, Math.min(norm.length(), i + 45)));
            }
            ttsSpeaking = true;
            ttsNext();
        });
    }

    private void ttsSpeakLine(final String text) {
        if (!ttsReady || tts == null) return;
        keepAwake(true);
        showTtsNoti(text);
        runOnUiThread(() -> {
            // 不要每句 stop()：stop + 重新入队会让系统 TTS 引擎反复重启，句间/段间会空 1~2 秒。
            // 用户主动停止时 JS 会调 AndroidTTS.stop()，这里只把下一句追加进队列。
            ttsQueue.clear();
            lineMode = true;
            ttsSpeaking = true;
            Bundle params = new Bundle();
            params.putString(TextToSpeech.Engine.KEY_PARAM_UTTERANCE_ID, "line");
            int r = tts.speak(text == null ? "" : text, TextToSpeech.QUEUE_ADD, params, "line_" + System.nanoTime());
            if (r != TextToSpeech.SUCCESS) ttsSpeaking = false;
        });
    }

    private void ttsStop() {
        serverStop();
        keepAwake(false);
        hideTtsNoti();
        ttsSpeaking = false;
        lineMode = false;
        ttsQueue.clear();
        runOnUiThread(() -> { if (tts != null) tts.stop(); });
    }

    private void ttsNext() {
        runOnUiThread(() -> {
            if (lineMode || !ttsSpeaking || tts == null) return;
            if (ttsQueue.isEmpty()) {
                ttsSpeaking = false;
                web.post(() -> web.evaluateJavascript("window.__ttsDone&&window.__ttsDone()", null));
                return;
            }
            String chunk = ttsQueue.remove(0);
            Bundle params = new Bundle();
            params.putString(TextToSpeech.Engine.KEY_PARAM_UTTERANCE_ID, "novel");
            int r = tts.speak(chunk, TextToSpeech.QUEUE_ADD, params, "novel_" + System.nanoTime());
            if (r != TextToSpeech.SUCCESS) ttsSpeaking = false;
        });
    }

    private String voiceList() {
        JSONArray arr = new JSONArray();
        if (tts != null && ttsReady) {
            try {
                java.util.Set<android.speech.tts.Voice> voices = tts.getVoices();
                if (voices != null) {
                    for (android.speech.tts.Voice v : voices) {
                        String loc = v.getLocale() == null ? "" : v.getLocale().toString();
                        if (!loc.toLowerCase().contains("zh") && !loc.toLowerCase().contains("cmn")) continue;
                        JSONObject o = new JSONObject();
                        o.put("n", v.getName());
                        o.put("l", loc + (v.getName().toLowerCase().contains("female") ? " 女声" : ""));
                        arr.put(o);
                    }
                }
            } catch (Exception ignored) {
            }
        }
        return arr.toString();
    }

    private void setVoice(final String name) {
        if (tts == null || !ttsReady || name == null || name.isEmpty()) return;
        runOnUiThread(() -> {
            try {
                java.util.Set<android.speech.tts.Voice> voices = tts.getVoices();
                if (voices != null) {
                    for (android.speech.tts.Voice v : voices) {
                        if (v.getName().equals(name)) {
                            tts.setVoice(v);
                            return;
                        }
                    }
                }
            } catch (Exception ignored) {
            }
        });
    }

    public class UiBridge {
        /** 阅读页状态：音量键只在阅读页拦截。 */
        @JavascriptInterface
        public void setReaderActive(boolean on) {
            readerActive = on;
        }

        /** 音量键翻页开关。 */
        @JavascriptInterface
        public void setVolumeTurn(boolean on) {
            volumeTurn = on;
        }

        /** 安卓 13+ 主动申请通知权限（首次开听书/追更时调用）。 */
        @JavascriptInterface
        public void askNotifyPermission() {
            runOnUiThread(() -> {
                try {
                    if (Build.VERSION.SDK_INT >= 33 && checkSelfPermission("android.permission.POST_NOTIFICATIONS")
                            != PackageManager.PERMISSION_GRANTED) {
                        requestPermissions(new String[]{"android.permission.POST_NOTIFICATIONS"}, 1001);
                    }
                } catch (Exception e) { }
            });
        }

        /** 追更本地通知：打开 App 时有新章节就弹一条。 */
        @JavascriptInterface
        public void notifyUpdate(final String title, final String text) {
            runOnUiThread(() -> {
                try {
                    if (Build.VERSION.SDK_INT >= 33 && checkSelfPermission("android.permission.POST_NOTIFICATIONS")
                            != PackageManager.PERMISSION_GRANTED) return;
                    android.app.Notification.Builder b = Build.VERSION.SDK_INT >= 26
                            ? new android.app.Notification.Builder(MainActivity.this, TTS_CHANNEL)
                            : new android.app.Notification.Builder(MainActivity.this);
                    b.setSmallIcon(getApplicationInfo().icon)
                            .setContentTitle(title == null ? "星空书城" : title)
                            .setContentText(text == null ? "" : text)
                            .setAutoCancel(true);
                    Intent open = new Intent(MainActivity.this, MainActivity.class);
                    b.setContentIntent(PendingIntent.getActivity(MainActivity.this, 1, open,
                            PendingIntent.FLAG_UPDATE_CURRENT | (Build.VERSION.SDK_INT >= 23 ? PendingIntent.FLAG_IMMUTABLE : 0)));
                    android.app.NotificationManager nm =
                            (android.app.NotificationManager) getSystemService(NOTIFICATION_SERVICE);
                    if (nm != null) nm.notify(7712, b.build());
                } catch (Exception e) { }
            });
        }

        /** 阅读页全屏：隐藏状态栏/导航栏，退出阅读恢复。 */
        @JavascriptInterface
        public void immersive(final boolean on) {
            runOnUiThread(() -> {
                try {
                    if (android.os.Build.VERSION.SDK_INT >= 30) {
                        android.view.WindowInsetsController c = getWindow().getInsetsController();
                        if (c != null) {
                            if (on) {
                                c.hide(android.view.WindowInsets.Type.systemBars());
                                c.setSystemBarsBehavior(android.view.WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE);
                            } else {
                                c.show(android.view.WindowInsets.Type.systemBars());
                            }
                        }
                    } else {
                        android.view.View v = getWindow().getDecorView();
                        if (on) v.setSystemUiVisibility(android.view.View.SYSTEM_UI_FLAG_FULLSCREEN
                                | android.view.View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                                | android.view.View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY);
                        else v.setSystemUiVisibility(android.view.View.SYSTEM_UI_FLAG_VISIBLE);
                    }
                } catch (Exception e) { }
            });
        }
    }

    public class TtsBridge {
        @JavascriptInterface
        public boolean available() {
            return ttsReady;
        }

        @JavascriptInterface
        public void speak(String text) {
            ttsStart(text);
        }

        @JavascriptInterface
        public void speakLine(String text) {
            ttsSpeakLine(text);
        }

        @JavascriptInterface
        public void stop() {
            ttsStop();
        }

        /** 在线 mp3：交给原生 MediaPlayer，息屏仍由前台服务+WakeLock 保活 */
        @JavascriptInterface
        public void playUrl(String url, float rate, String label) {
            playServerUrl(url, rate, label);
        }

        @JavascriptInterface
        public void preloadUrl(String url) {
            preloadServerUrl(url);
        }

        @JavascriptInterface
        public void stopServer() {
            runOnUiThread(MainActivity.this::serverStop);
        }

        @JavascriptInterface
        public void warmup() {
            ttsWarmup();
        }

        @JavascriptInterface
        public String voices() {
            return voiceList();
        }

        @JavascriptInterface
        public int battery() {
            try {
                android.os.BatteryManager bm = (android.os.BatteryManager) getSystemService(BATTERY_SERVICE);
                return bm == null ? -1 : bm.getIntProperty(android.os.BatteryManager.BATTERY_PROPERTY_CAPACITY);
            } catch (Exception e) {
                return -1;
            }
        }

        @JavascriptInterface
        public void setVoice(String name) {
            MainActivity.this.setVoice(name);
        }

        @JavascriptInterface
        public void setRate(float rate) {
            MainActivity.this.setTtsRate(rate);
            if (serverPlayer != null) applyServerRate(serverPlayer, rate);
        }

        /** 客户端已安装的版本号，供「关于应用」显示，方便确认更新到底装上了没 */
        @JavascriptInterface
        public String appVersion() {
            return BuildConfig.VERSION_NAME;
        }

        /** 网页端点「检查更新」时手动触发一次版本检查 */
        @JavascriptInterface
        public void checkUpdateNow() {
            String base = sp.getString(KEY_URL, "");
            MainActivity.this.runOnUiThread(() -> checkUpdate(base, true));
        }

        /** 供网页端「设置 → 服务器地址」读取当前地址 */
        @JavascriptInterface
        public String getServer() {
            return normalizeBase(sp.getString(KEY_URL, ""));
        }

        /** 供网页端「设置 → 服务器地址」保存并重连（支持外网反代 https 地址） */
        @JavascriptInterface
        public void setServer(String url) {
            if (url == null) return;
            String u0 = url.trim();
            while (u0.endsWith("/")) u0 = u0.substring(0, u0.length() - 1);
            final String u = u0;
            if (u.isEmpty()) {
                sp.edit().remove(KEY_URL).apply();
                runOnUiThread(() -> { hideError(); web.loadUrl(CONNECT_PAGE); });
                return;
            }
            sp.edit().putString(KEY_URL, u).apply();
            runOnUiThread(() -> {
                hideError();
                web.loadUrl(u);
            });
        }

        /** 连接页：保存地址并把飞牛账号一次性交给网页登录，密码不落盘 */
        @JavascriptInterface
        public void connect(String url, String user, String pass, boolean remember) {
            if (url == null) return;
            String u = url.trim();
            while (u.endsWith("/")) u = u.substring(0, u.length() - 1);
            if (u.isEmpty()) return;
            sp.edit().putString(KEY_URL, u).apply();
            if (remember && user != null && !user.isEmpty()) sp.edit().putString(KEY_USER, user).apply();
            else sp.edit().remove(KEY_USER).apply();
            pendingUser = user == null ? "" : user.trim();
            pendingPass = pass == null ? "" : pass;
            final String target = u;
            runOnUiThread(() -> {
                hideError();
                web.loadUrl(target);
                checkUpdate(target);
            });
        }

        /** 阅读设置备份：WebView localStorage 被系统清掉时，仍能恢复字号/字体/行距 */
        @JavascriptInterface
        public String readerPrefs() {
            return sp.getString(KEY_READER, "");
        }

        @JavascriptInterface
        public void saveReaderPrefs(String json) {
            if (json == null || json.isEmpty()) return;
            sp.edit().putString(KEY_READER, json).apply();
        }

        /** 网页启动时取一次账号密码；取完即清空内存，不写进 localStorage */
        @JavascriptInterface
        public String takeLoginTicket() {
            if (pendingUser.isEmpty() || pendingPass.isEmpty()) return "";
            try {
                JSONObject o = new JSONObject();
                o.put("user", pendingUser);
                o.put("password", pendingPass);
                return o.toString();
            } catch (Exception e) {
                return "";
            } finally {
                pendingUser = "";
                pendingPass = "";
            }
        }

        @JavascriptInterface
        public String savedUser() {
            return sp.getString(KEY_USER, "");
        }

        @JavascriptInterface
        public void openServerSettings() {
            runOnUiThread(MainActivity.this::showServerDialog);
        }

        /** 登录页/连接页：局域网 UDP 广播发现本服务，回调给网页 */
        @JavascriptInterface
        public void discoverServers() {
            new Thread(() -> {
                JSONArray arr = new JSONArray();
                try (DatagramSocket socket = new DatagramSocket()) {
                    socket.setBroadcast(true);
                    socket.setSoTimeout(500);
                    byte[] req = "NOVELSITE_DISCOVER_V1".getBytes("UTF-8");
                    socket.send(new DatagramPacket(req, req.length,
                            InetAddress.getByName("255.255.255.255"), 8099));
                    long end = System.currentTimeMillis() + 3200;
                    Set<String> seen = new HashSet<>();
                    while (System.currentTimeMillis() < end) {
                        byte[] buf = new byte[1024];
                        DatagramPacket res = new DatagramPacket(buf, buf.length);
                        try {
                            socket.receive(res);
                        } catch (SocketTimeoutException te) {
                            continue;
                        } catch (Exception e) {
                            break;
                        }
                        try {
                            JSONObject o = new JSONObject(new String(res.getData(), 0, res.getLength(), "UTF-8"));
                            String host = res.getAddress().getHostAddress();
                            int port = o.optInt("port", 8090);
                            String key = host + ":" + port;
                            if (seen.contains(key)) continue;
                            seen.add(key);
                            arr.put(new JSONObject()
                                    .put("name", o.optString("name", "星空书城"))
                                    .put("host", host)
                                    .put("port", port)
                                    .put("version", o.optString("version", "")));
                        } catch (Exception ignore) { }
                    }
                } catch (Exception ignore) { }
                final String cb = "window.__onDiscovery&&window.__onDiscovery(" + arr.toString() + ")";
                runOnUiThread(() -> {
                    try { web.evaluateJavascript(cb, null); } catch (Exception ignore) { }
                });
            }).start();
        }

        /** 「我的下载」底部：手机总容量/可用，以及本应用数据占用 */
        @JavascriptInterface
        public String storageInfo() {
            try {
                StatFs stat = new StatFs(Environment.getDataDirectory().getPath());
                long total = stat.getTotalBytes();
                long free = stat.getAvailableBytes();
                long app = dirSize(new File(getApplicationInfo().dataDir));
                JSONObject o = new JSONObject();
                o.put("total", total);
                o.put("free", free);
                o.put("used", Math.max(0, total - free));
                o.put("app", app);
                return o.toString();
            } catch (Exception e) {
                return "{}";
            }
        }
    }

    private long dirSize(File f) {
        if (f == null || !f.exists()) return 0;
        if (f.isFile()) return f.length();
        long n = 0;
        File[] kids = f.listFiles();
        if (kids != null) for (File k : kids) n += dirSize(k);
        return n;
    }

    /** 朗读语速：0.5–3.0 倍速，立即对当前引擎生效 */
    private void setTtsRate(float rate) {
        if (rate < 0.5f) rate = 0.5f;
        if (rate > 3.0f) rate = 3.0f;
        ttsRate = rate;
        runOnUiThread(() -> {
            if (tts != null) {
                try {
                    tts.setSpeechRate(ttsRate);
                } catch (Exception ignored) {
                }
            }
        });
    }

    // ---------- 连接失败兜底 ----------
    private void reloadCurrent() {
        String u = sp.getString(KEY_URL, "");
        hideError();
        if (u == null || u.isEmpty()) {
            if (web != null) web.loadUrl(CONNECT_PAGE);
            return;
        }
        if (web != null) web.loadUrl(u);
        checkUpdate(u);
    }

    private void showError(String target, String desc) {
        if (errBox == null || errText == null) return;
        StringBuilder sb = new StringBuilder();
        sb.append("打不开服务器\n\n");
        sb.append("地址：").append(target == null ? "" : target).append("\n");
        if (desc != null && !desc.isEmpty()) sb.append("原因：").append(desc).append("\n");
        sb.append("\n常见原因：\n");
        sb.append("1. 不在同一局域网时，192.168.x.x 这类地址外网访问不到；\n");
        sb.append("2. 反向代理域名/端口没通，或域名解析失败；\n");
        sb.append("3. NAS 上的「星空书城」应用没启动；\n");
        sb.append("4. 反向代理的目标没指向书城的 8090 端口。\n\n");
        sb.append("可以点「修改服务器地址」重填，或点「进入离线书库」先看已下载的书。");
        errText.setText(sb.toString());
        errText.setTextAlignment(View.TEXT_ALIGNMENT_CENTER);
        errBox.setVisibility(View.VISIBLE);
    }

    private void hideError() {
        if (errBox != null) errBox.setVisibility(View.GONE);
    }

    private void showServerDialog() {
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        int pad = (int) (20 * getResources().getDisplayMetrics().density);
        box.setPadding(pad, pad, pad, pad);

        EditText input = new EditText(this);
        input.setInputType(InputType.TYPE_TEXT_VARIATION_URI);
        input.setSingleLine(true);
        input.setHint("192.168.1.99:8090 或 https://你的域名");
        input.setText(sp.getString(KEY_URL, ""));
        box.addView(input);

        new AlertDialog.Builder(this)
                .setTitle("服务器地址")
                .setMessage("局域网填 http://192.168.1.99:8090；外网填反向代理地址，例如 https://你的域名（不要带结尾斜杠）")
                .setView(box)
                .setPositiveButton("保存并打开", (d, w) -> {
                    String u = input.getText().toString().trim();
                    if (u.isEmpty()) {
                        sp.edit().remove(KEY_URL).apply();
                        hideError();
                        web.loadUrl(CONNECT_PAGE);
                        return;
                    }
                    if (!u.startsWith("http://") && !u.startsWith("https://")) u = "http://" + u;
                    while (u.endsWith("/")) u = u.substring(0, u.length() - 1);
                    sp.edit().putString(KEY_URL, u).apply();
                    hideError();
                    web.loadUrl(u);
                    checkUpdate(u);
                })
                .setNegativeButton("取消", null)
                .show();
    }

    @Override
    public boolean onKeyDown(int keyCode, KeyEvent event) {
        if (readerActive && volumeTurn
                && (keyCode == KeyEvent.KEYCODE_VOLUME_UP || keyCode == KeyEvent.KEYCODE_VOLUME_DOWN)) {
            if (web != null) {
                int dir = keyCode == KeyEvent.KEYCODE_VOLUME_UP ? -1 : 1;
                web.evaluateJavascript("window.onVolumePage&&window.onVolumePage(" + dir + ")", null);
            }
            return true;
        }
        if (keyCode == KeyEvent.KEYCODE_BACK && web != null && web.canGoBack()) {
            web.goBack();
            return true;
        }
        return super.onKeyDown(keyCode, event);
    }

    @Override
    protected void onDestroy() {
        ttsStop();
        if (tts != null) { tts.shutdown(); tts = null; }
        if (web != null) {
            web.loadUrl("about:blank");
            web.destroy();
        }
        super.onDestroy();
    }
}
