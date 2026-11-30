package app.saathi

import android.content.Context

class Prefs(context: Context) {
    private val sp = context.getSharedPreferences("saathi", Context.MODE_PRIVATE)

    /** e.g. "http://192.168.1.10:8000" or "https://saathi-xyz.a.run.app", no trailing slash */
    var serverUrl: String
        get() = sp.getString("server_url", "") ?: ""
        set(value) = sp.edit().putString("server_url", value.trimEnd('/')).apply()

    /** SHA-256 of the self-signed certificate the user chose to trust ("" = none). */
    var certPin: String
        get() = sp.getString("cert_pin", "") ?: ""
        set(value) = sp.edit().putString("cert_pin", value).apply()

    /** Reminder ids that currently have an alarm set. */
    var scheduled: Set<String>
        get() = sp.getStringSet("scheduled", emptySet()) ?: emptySet()
        set(value) = sp.edit().putStringSet("scheduled", value).apply()

    var askedNotifications: Boolean
        get() = sp.getBoolean("asked_notifications", false)
        set(value) = sp.edit().putBoolean("asked_notifications", value).apply()
}
