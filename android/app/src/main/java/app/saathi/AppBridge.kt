package app.saathi

import android.webkit.JavascriptInterface

/** window.SaathiApp in the page (frontend/js/features/android.js). */
class AppBridge(private val activity: MainActivity) {

    @JavascriptInterface
    fun remindersChanged() = ReminderSync.now(activity)

    @JavascriptInterface
    fun changeServer() = activity.runOnUiThread { activity.openSetup() }

    @JavascriptInterface
    fun retry() = activity.runOnUiThread { activity.loadServer() }

    @JavascriptInterface
    fun version(): String = BuildConfig.VERSION_NAME

    /** "open calculator": true if an app opened (Apps.kt). */
    @JavascriptInterface
    fun openApp(key: String, pkg: String, name: String): Boolean = Apps.open(activity, key, pkg, name)
}
