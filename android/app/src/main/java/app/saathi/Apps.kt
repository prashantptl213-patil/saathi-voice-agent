package app.saathi

import android.app.Activity
import android.content.ActivityNotFoundException
import android.content.Intent
import android.content.pm.PackageManager
import android.provider.AlarmClock
import android.provider.MediaStore
import android.provider.Settings

/**
 * "Open calculator", "WhatsApp kholo": start an app on this phone. Tried in order: the usual package
 * (from frontend/js/actions/handoff.js), the system's app for that kind (any brand's calculator or camera),
 * then an installed app whose name matches what was said. Only launcher apps and a few system screens.
 */
object Apps {
    private val KIND = mapOf(
        "calculator" to Intent.CATEGORY_APP_CALCULATOR,
        "gallery" to Intent.CATEGORY_APP_GALLERY,
        "contacts" to Intent.CATEGORY_APP_CONTACTS,
        "messages" to Intent.CATEGORY_APP_MESSAGING,
        "calendar" to Intent.CATEGORY_APP_CALENDAR,
        "music" to Intent.CATEGORY_APP_MUSIC,
        "browser" to Intent.CATEGORY_APP_BROWSER,
        "files" to "android.intent.category.APP_FILES",
    )

    fun open(activity: Activity, key: String, pkg: String, name: String): Boolean {
        val pm = activity.packageManager
        val tries = buildList {
            if (pkg.isNotBlank()) pm.getLaunchIntentForPackage(pkg)?.let { add(it) }
            when (key) {
                "camera" -> add(Intent(MediaStore.INTENT_ACTION_STILL_IMAGE_CAMERA))
                "clock" -> add(Intent(AlarmClock.ACTION_SHOW_ALARMS))
                "phone_settings" -> add(Intent(Settings.ACTION_SETTINGS))
                "dialer" -> add(Intent(Intent.ACTION_DIAL))
            }
            KIND[key]?.let { add(Intent.makeMainSelectorActivity(Intent.ACTION_MAIN, it)) }
            byName(pm, name)?.let { add(it) }
        }
        for (intent in tries) {
            try {
                activity.startActivity(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
                return true
            } catch (e: ActivityNotFoundException) {
                // try the next way
            } catch (e: SecurityException) {
                // an app that doesn't allow being started this way
            }
        }
        return false
    }

    /** An installed app whose name is what was said ("Cred", "Swiggy"), exact match first. */
    private fun byName(pm: PackageManager, name: String): Intent? {
        val want = name.trim().lowercase()
        if (want.length < 2) return null
        val apps = pm.queryIntentActivities(Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER), 0)
        val label = { r: android.content.pm.ResolveInfo -> r.loadLabel(pm).toString().lowercase() }
        val hit = apps.firstOrNull { label(it) == want } ?: apps.firstOrNull { label(it).startsWith(want) }
            ?: apps.firstOrNull { want.length >= 4 && label(it).contains(want) }
        return hit?.let { pm.getLaunchIntentForPackage(it.activityInfo.packageName) }
    }
}
