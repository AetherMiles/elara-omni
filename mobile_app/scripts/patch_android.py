"""Patch Capacitor Android project: Full UI Bundle, Edge-to-Edge, Stream, Storage & Reminders."""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "native_templates"
JAVA_TEMPLATES_DIR = TEMPLATES_DIR / "java" / "ai" / "elara" / "omni"
RES_TEMPLATES_DIR = TEMPLATES_DIR / "res"


def _read_template(rel_path: str) -> str:
    path = TEMPLATES_DIR / rel_path
    return path.read_text(encoding="utf-8") if path.is_file() else ""


ACCESSIBILITY_CONFIG_XML = _read_template("res/xml/elara_accessibility_config.xml")
FILE_PATHS_XML = _read_template("res/xml/file_paths.xml")
PLAN_WIDGET_INFO_XML = _read_template("res/xml/elara_plan_widget_info.xml")
WIDGET_BG_XML = _read_template("res/drawable/elara_widget_bg.xml")
WIDGET_BG_DARK_XML = _read_template("res/drawable/elara_widget_bg_dark.xml")
WIDGET_BADGE_XML = _read_template("res/drawable/elara_widget_badge.xml")
WIDGET_BADGE_DARK_XML = _read_template("res/drawable/elara_widget_badge_dark.xml")
PLAN_WIDGET_LAYOUT_XML = _read_template("res/layout/elara_plan_widget.xml")

ACCESSIBILITY_SERVICE_JAVA = _read_template("java/ai/elara/omni/ElaraAccessibilityService.java")
PLAN_WIDGET_PROVIDER_JAVA = _read_template("java/ai/elara/omni/ElaraPlanWidgetProvider.java")
REMINDER_RECEIVER_JAVA = _read_template("java/ai/elara/omni/ElaraReminderReceiver.java")
MAIN_ACTIVITY_JAVA = _read_template("java/ai/elara/omni/MainActivity.java")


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


def _copy_tree(src_root: Path, dst_root: Path) -> None:
    if not src_root.is_dir():
        return
    for src in src_root.rglob("*"):
        if not src.is_file():
            continue
        rel = src.relative_to(src_root)
        dst = dst_root / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)


def patch_android_project(mobile_dir: Path) -> None:
    """Bundle full web UI + jsQR and patch Android project from native_templates/."""
    version = json.loads((mobile_dir / "package.json").read_text(encoding="utf-8"))["version"]
    major, minor, patch = map(int, version.split("."))
    code = major * 1000000 + minor * 1000 + patch

    _sync_full_web_ui(mobile_dir)

    jsqr_src = mobile_dir / "node_modules" / "jsqr" / "dist" / "jsQR.js"
    if not jsqr_src.is_file():
        jsqr_src = mobile_dir.parent / "elara_omni" / "web" / "vendor" / "jsQR.js"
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
        "android.permission.VIBRATE",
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
            '                <action android:name="ai.elara.omni.WIDGET_TOGGLE_TASK" />\n'
            "            </intent-filter>\n"
            "            <meta-data\n"
            '                android:name="android.appwidget.provider"\n'
            '                android:resource="@xml/elara_plan_widget_info" />\n'
            "        </receiver>\n"
            "    </application>"
        )
        m_txt = m_txt.replace("</application>", widget_xml, 1)
    if "ElaraReminderReceiver" not in m_txt and "</application>" in m_txt:
        reminder_xml = (
            "        <receiver\n"
            '            android:name=".ElaraReminderReceiver"\n'
            '            android:exported="false" />\n'
            "    </application>"
        )
        m_txt = m_txt.replace("</application>", reminder_xml, 1)
    manifest.write_text(m_txt, encoding="utf-8")

    src_main = mobile_dir / "android" / "app" / "src" / "main"
    res_dir = src_main / "res"
    templates = mobile_dir / "native_templates"
    if not templates.is_dir():
        templates = TEMPLATES_DIR
    _copy_tree(templates / "res", res_dir)
    _copy_tree(templates / "java", src_main / "java")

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


if __name__ == "__main__":
    patch_android_project(Path(__file__).resolve().parent.parent)
