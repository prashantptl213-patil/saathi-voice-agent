package app.saathi

import android.app.NotificationManager
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent

/** An alarm went off (ring) or the user tapped "Snooze 10 min" on the notification. */
class ReminderReceiver : BroadcastReceiver() {

    override fun onReceive(context: Context, intent: Intent) {
        val id = intent.getIntExtra(Reminders.EXTRA_ID, -1)
        val text = intent.getStringExtra(Reminders.EXTRA_TEXT).orEmpty()
        if (id < 0) return
        when (intent.action) {
            ACTION_RING -> ring(context, id, text)
            ACTION_SNOOZE -> snooze(context, id, text)
        }
    }

    private fun ring(context: Context, id: Int, text: String) {
        // with the app open the page already speaks the reminder
        if (!App.visible) Reminders.notify(context, id, text)
        val server = Prefs(context).serverUrl
        background {
            // mark it done on the server (a repeating one moves to its next time), then pick up the next alarm
            runCatching { Api.post(server, "/api/reminders/$id/rung") }
            ReminderSync.now(context)
        }
    }

    private fun snooze(context: Context, id: Int, text: String) {
        context.getSystemService(NotificationManager::class.java).cancel(id)
        val server = Prefs(context).serverUrl
        background {
            val ok = runCatching { Api.post(server, "/api/reminders/$id/snooze", """{"minutes": 10}""") }.isSuccess
            if (ok) {
                ReminderSync.now(context)   // the server made a new reminder; sync sets its alarm
            } else {
                Reminders.setAlarm(context, id, text, System.currentTimeMillis() + 10 * 60_000)   // offline
            }
        }
    }

    private fun background(block: () -> Unit) {
        val result = goAsync()
        Thread {
            try { block() } finally { result.finish() }
        }.start()
    }

    companion object {
        const val ACTION_RING = "app.saathi.RING"
        const val ACTION_SNOOZE = "app.saathi.SNOOZE"
    }
}
