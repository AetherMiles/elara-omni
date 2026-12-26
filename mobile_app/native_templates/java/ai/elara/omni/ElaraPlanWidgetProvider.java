package ai.elara.omni;

import android.app.PendingIntent;
import android.appwidget.AppWidgetManager;
import android.appwidget.AppWidgetProvider;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.view.View;
import android.widget.RemoteViews;
import org.json.JSONArray;
import org.json.JSONObject;

public class ElaraPlanWidgetProvider extends AppWidgetProvider {
    public static final String ACTION_TOGGLE_TASK = "ai.elara.omni.WIDGET_TOGGLE_TASK";
    public static final String EXTRA_TASK_ID = "task_id";

    private static final String PREFS = "elara_widget_prefs";
    private static final String KEY_TASKS = "tasks_json";
    private static final String KEY_TITLE = "widget_title";
    private static final String KEY_DARK = "widget_dark";
    private static final String KEY_TOGGLED = "toggled_ids_json";

    public static void saveAndRefresh(Context ctx, String tasksJson, String title) {
        SharedPreferences sp = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        saveAndRefresh(ctx, tasksJson, title, sp.getBoolean(KEY_DARK, false));
    }

    public static void saveAndRefresh(Context ctx, String tasksJson, String title, boolean dark) {
        SharedPreferences sp = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        sp.edit()
                .putString(KEY_TASKS, tasksJson == null ? "[]" : tasksJson)
                .putString(KEY_TITLE, title == null || title.isEmpty() ? "✦ 今日与今晚规划" : title)
                .putBoolean(KEY_DARK, dark)
                .apply();
        updateAllWidgets(ctx);
    }

    public static String consumeToggledIdsJson(Context ctx) {
        SharedPreferences sp = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        String out = sp.getString(KEY_TOGGLED, "[]");
        if (!"[]".equals(out)) {
            sp.edit().putString(KEY_TOGGLED, "[]").apply();
        }
        return out == null ? "[]" : out;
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
    public void onReceive(Context context, Intent intent) {
        super.onReceive(context, intent);
        if (context == null || intent == null) {
            return;
        }
        if (ACTION_TOGGLE_TASK.equals(intent.getAction())) {
            String tid = intent.getStringExtra(EXTRA_TASK_ID);
            if (tid != null && !tid.trim().isEmpty()) {
                markTaskDoneInWidget(context, tid.trim());
            }
        }
    }

    private static void markTaskDoneInWidget(Context ctx, String taskId) {
        SharedPreferences sp = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        try {
            JSONArray tasks = new JSONArray(sp.getString(KEY_TASKS, "[]"));
            JSONArray next = new JSONArray();
            for (int i = 0; i < tasks.length(); i++) {
                JSONObject it = tasks.optJSONObject(i);
                if (it == null) {
                    continue;
                }
                if (taskId.equals(it.optString("id", ""))) {
                    continue;
                }
                next.put(it);
            }
            JSONArray toggled = new JSONArray(sp.getString(KEY_TOGGLED, "[]"));
            toggled.put(taskId);
            sp.edit()
                    .putString(KEY_TASKS, next.toString())
                    .putString(KEY_TOGGLED, toggled.toString())
                    .apply();
            ElaraReminderReceiver.cancel(ctx, taskId + "_pre");
            ElaraReminderReceiver.cancel(ctx, taskId + "_due");
            updateAllWidgets(ctx);
        } catch (Exception ignored) {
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
        boolean dark = sp.getBoolean(KEY_DARK, false);
        RemoteViews views = new RemoteViews(ctx.getPackageName(), R.layout.elara_plan_widget);
        views.setTextViewText(R.id.w_header_title, title);
        views.setInt(
                R.id.widget_root,
                "setBackgroundResource",
                dark ? R.drawable.elara_widget_bg_dark : R.drawable.elara_widget_bg
        );
        views.setInt(
                R.id.w_count_badge,
                "setBackgroundResource",
                dark ? R.drawable.elara_widget_badge_dark : R.drawable.elara_widget_badge
        );
        int textPrimary = Color.parseColor(dark ? "#F0F4FC" : "#181C26");
        int textMuted = Color.parseColor(dark ? "#9AA5BD" : "#6B7488");
        int badgeColor = Color.parseColor(dark ? "#A6BEFF" : "#2E4296");
        int timeColor = Color.parseColor(dark ? "#5AD294" : "#2D7D54");
        int checkColor = Color.parseColor(dark ? "#8DA7FF" : "#5D74D6");
        views.setTextColor(R.id.w_header_title, textPrimary);
        views.setTextColor(R.id.w_count_badge, badgeColor);
        views.setTextColor(R.id.w_btn_add, checkColor);
        views.setTextColor(R.id.w_empty, textMuted);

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
        int[] checkIds = {
                R.id.w_check_0, R.id.w_check_1, R.id.w_check_2, R.id.w_check_3, R.id.w_check_4
        };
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
                String tid = it.optString("id", "").trim();
                String tm = it.optString("time", "").trim();
                String txt = it.optString("title", "").trim();
                if (txt.isEmpty()) {
                    continue;
                }
                views.setViewVisibility(rowIds[shown], View.VISIBLE);
                views.setTextViewText(checkIds[shown], "○");
                views.setTextColor(checkIds[shown], checkColor);
                views.setTextViewText(timeIds[shown], tm.isEmpty() ? "全天" : tm);
                views.setTextColor(timeIds[shown], tm.isEmpty() ? textMuted : timeColor);
                views.setTextViewText(titleIds[shown], txt);
                views.setTextColor(titleIds[shown], textPrimary);
                if (!tid.isEmpty()) {
                    Intent toggle = new Intent(ctx, ElaraPlanWidgetProvider.class);
                    toggle.setAction(ACTION_TOGGLE_TASK);
                    toggle.putExtra(EXTRA_TASK_ID, tid);
                    PendingIntent tpi = PendingIntent.getBroadcast(
                            ctx,
                            3100 + shown,
                            toggle,
                            PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE
                    );
                    views.setOnClickPendingIntent(checkIds[shown], tpi);
                }
                shown++;
            }
        } catch (Exception ignored) {
        }

        views.setViewVisibility(R.id.w_empty, shown == 0 ? View.VISIBLE : View.GONE);
        views.setTextViewText(R.id.w_count_badge, total > 0 ? total + " 项待办" : "空闲");
        mgr.updateAppWidget(appWidgetId, views);
    }
}
