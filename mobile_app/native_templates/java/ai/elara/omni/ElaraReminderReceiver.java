package ai.elara.omni;

import android.app.AlarmManager;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.os.Build;
import androidx.core.app.NotificationCompat;

public class ElaraReminderReceiver extends BroadcastReceiver {
    public static final String CHANNEL_ID = "elara_plan_reminders";
    public static final String EXTRA_ID = "rem_id";
    public static final String EXTRA_TITLE = "rem_title";
    public static final String EXTRA_BODY = "rem_body";

    private static int requestCodeFor(String id) {
        String safe = id == null ? "default" : id;
        return 20000 + (Math.abs(safe.hashCode()) & 0x00FFFFFF);
    }

    public static boolean schedule(
            Context ctx, String id, long triggerAtMs, String title, String body
    ) {
        if (ctx == null || id == null || id.trim().isEmpty()) {
            return false;
        }
        if (triggerAtMs <= System.currentTimeMillis() + 5000L) {
            return false;
        }
        AlarmManager am = (AlarmManager) ctx.getSystemService(Context.ALARM_SERVICE);
        if (am == null) {
            return false;
        }
        Intent intent = new Intent(ctx, ElaraReminderReceiver.class);
        intent.putExtra(EXTRA_ID, id);
        intent.putExtra(EXTRA_TITLE, title == null ? "ELARA 规划提醒" : title);
        intent.putExtra(EXTRA_BODY, body == null ? "" : body);
        int reqCode = requestCodeFor(id);
        PendingIntent pi = PendingIntent.getBroadcast(
                ctx,
                reqCode,
                intent,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE
        );
        try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) {
                am.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, triggerAtMs, pi);
            } else {
                am.set(AlarmManager.RTC_WAKEUP, triggerAtMs, pi);
            }
            return true;
        } catch (Exception e) {
            return false;
        }
    }

    public static void cancel(Context ctx, String id) {
        if (ctx == null || id == null || id.trim().isEmpty()) {
            return;
        }
        AlarmManager am = (AlarmManager) ctx.getSystemService(Context.ALARM_SERVICE);
        if (am == null) {
            return;
        }
        Intent intent = new Intent(ctx, ElaraReminderReceiver.class);
        PendingIntent pi = PendingIntent.getBroadcast(
                ctx,
                requestCodeFor(id),
                intent,
                PendingIntent.FLAG_NO_CREATE | PendingIntent.FLAG_IMMUTABLE
        );
        if (pi != null) {
            am.cancel(pi);
            pi.cancel();
        }
    }

    @Override
    public void onReceive(Context context, Intent intent) {
        if (context == null || intent == null) {
            return;
        }
        String id = intent.getStringExtra(EXTRA_ID);
        String title = intent.getStringExtra(EXTRA_TITLE);
        String body = intent.getStringExtra(EXTRA_BODY);
        if (title == null || title.trim().isEmpty()) {
            title = "✦ ELARA 规划提醒";
        }
        NotificationManager nm = (NotificationManager) context.getSystemService(
                Context.NOTIFICATION_SERVICE
        );
        if (nm == null) {
            return;
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            NotificationChannel ch = new NotificationChannel(
                    CHANNEL_ID,
                    "ELARA 规划日程锁屏提醒",
                    NotificationManager.IMPORTANCE_HIGH
            );
            ch.enableVibration(true);
            ch.setLockscreenVisibility(NotificationCompat.VISIBILITY_PUBLIC);
            nm.createNotificationChannel(ch);
        }
        Intent open = new Intent(context, MainActivity.class);
        open.putExtra("elara_open_view", "companion");
        open.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TOP);
        PendingIntent contentPi = PendingIntent.getActivity(
                context,
                requestCodeFor(id) + 1,
                open,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE
        );
        NotificationCompat.Builder nb = new NotificationCompat.Builder(context, CHANNEL_ID)
                .setSmallIcon(android.R.drawable.ic_lock_idle_alarm)
                .setContentTitle(title)
                .setContentText(body == null ? "" : body)
                .setStyle(new NotificationCompat.BigTextStyle().bigText(body == null ? "" : body))
                .setPriority(NotificationCompat.PRIORITY_HIGH)
                .setCategory(NotificationCompat.CATEGORY_REMINDER)
                .setVisibility(NotificationCompat.VISIBILITY_PUBLIC)
                .setAutoCancel(true)
                .setContentIntent(contentPi);
        nm.notify(requestCodeFor(id), nb.build());
    }
}
