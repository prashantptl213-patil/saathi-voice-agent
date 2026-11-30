package app.saathi

import android.app.Application
import android.app.NotificationChannel
import android.app.NotificationManager

class App : Application() {

    override fun onCreate() {
        super.onCreate()
        val channel = NotificationChannel(
            Reminders.CHANNEL, getString(R.string.channel_reminders), NotificationManager.IMPORTANCE_HIGH
        )
        getSystemService(NotificationManager::class.java).createNotificationChannel(channel)
        Api.pin = Prefs(this).certPin
        ReminderSync.schedulePeriodic(this)
    }

    companion object {
        /** True while the Saathi screen is showing; the page then rings reminders itself. */
        @Volatile
        var visible = false
    }
}
