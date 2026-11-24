package app.saathi

import android.Manifest
import android.app.AlarmManager
import android.app.Notification
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import org.json.JSONObject
import java.time.OffsetDateTime

data class Reminder(val id: Int, val text: String, val dueAt: Long)

/**
 * Reminders ring on the phone itself: we copy the pending list from the server and set an alarm for each one.
 * That way they still ring when the server is asleep (e.g. Cloud Run with zero instances).
 */
object Reminders {
    const val CHANNEL = "reminders"
    const val EXTRA_ID = "id"
    const val EXTRA_TEXT = "text"

    fun parse(json: String): List<Reminder> {
        val arr = JSONObject(json).getJSONArray("reminders")
        return (0 until arr.length()).mapNotNull { i ->
            val r = arr.getJSONObject(i)
            runCatching {
                Reminder(r.getInt("id"), r.getString("text"),
                    OffsetDateTime.parse(r.getString("due_at")).toInstant().toEpochMilli())
            }.getOrNull()
        }
    }

    /** Set an alarm for every upcoming reminder and cancel the ones that are gone from the server. */
    fun schedule(context: Context, reminders: List<Reminder>) {
        val prefs = Prefs(context)
        val now = System.currentTimeMillis()
        val upcoming = reminders.filter { it.dueAt > now - 60_000 }
        for (gone in prefs.scheduled - upcoming.map { it.id.toString() }.toSet()) {
            alarms(context).cancel(pending(context, gone.toInt(), ""))
        }
        upcoming.forEach { setAlarm(context, it.id, it.text, maxOf(it.dueAt, now + 1_000)) }
        prefs.scheduled = upcoming.map { it.id.toString() }.toSet()
    }

    fun setAlarm(context: Context, id: Int, text: String, at: Long) {
        val am = alarms(context)
        val pi = pending(context, id, text)
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.S || am.canScheduleExactAlarms()) {
            am.setExactAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at, pi)
        } else {
            am.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at, pi)   // may be a few minutes late
        }
    }

    fun notify(context: Context, id: Int, text: String) {
        if (Build.VERSION.SDK_INT >= 33 &&
            context.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) return
        val open = PendingIntent.getActivity(
            context, id, Intent(context, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE
        )
        val snooze = PendingIntent.getBroadcast(
            context, id,
            Intent(context, ReminderReceiver::class.java)
                .setAction(ReminderReceiver.ACTION_SNOOZE)
                .putExtra(EXTRA_ID, id).putExtra(EXTRA_TEXT, text),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
        )
        val n = Notification.Builder(context, CHANNEL)
            .setSmallIcon(R.drawable.ic_notification)
            .setContentTitle(context.getString(R.string.reminder_title))
            .setContentText(text)
            .setStyle(Notification.BigTextStyle().bigText(text))
            .setCategory(Notification.CATEGORY_REMINDER)
            .setContentIntent(open)
            .setAutoCancel(true)
            .addAction(Notification.Action.Builder(null, context.getString(R.string.snooze), snooze).build())
            .build()
        context.getSystemService(NotificationManager::class.java).notify(id, n)
    }

    private fun alarms(context: Context) = context.getSystemService(AlarmManager::class.java)

    private fun pending(context: Context, id: Int, text: String): PendingIntent = PendingIntent.getBroadcast(
        context, id,
        Intent(context, ReminderReceiver::class.java)
            .setAction(ReminderReceiver.ACTION_RING)
            .putExtra(EXTRA_ID, id).putExtra(EXTRA_TEXT, text),
        PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
    )
}
