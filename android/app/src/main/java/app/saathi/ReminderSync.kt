package app.saathi

import android.content.Context
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.util.concurrent.TimeUnit

/** Copies the server's pending reminders into local alarms. */
class ReminderSync(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {

    override suspend fun doWork(): Result = withContext(Dispatchers.IO) {
        val server = Prefs(applicationContext).serverUrl
        if (server.isEmpty()) return@withContext Result.success()
        try {
            Reminders.schedule(applicationContext, Reminders.parse(Api.get(server, "/api/reminders")))
            Result.success()
        } catch (e: Api.HttpError) {
            Result.success()   // logged out or old server: keep the alarms we have
        } catch (e: Exception) {
            if (runAttemptCount < 3) Result.retry() else Result.success()
        }
    }

    companion object {
        private val online = Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build()

        fun schedulePeriodic(context: Context) {
            val work = PeriodicWorkRequestBuilder<ReminderSync>(15, TimeUnit.MINUTES).setConstraints(online).build()
            WorkManager.getInstance(context)
                .enqueueUniquePeriodicWork("reminder-sync", ExistingPeriodicWorkPolicy.KEEP, work)
        }

        fun now(context: Context) {
            val work = OneTimeWorkRequestBuilder<ReminderSync>().setConstraints(online).build()
            WorkManager.getInstance(context).enqueueUniqueWork("reminder-sync-now", ExistingWorkPolicy.REPLACE, work)
        }
    }
}
