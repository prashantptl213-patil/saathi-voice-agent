package app.saathi

import android.webkit.CookieManager
import java.net.HttpURLConnection
import java.net.URL
import javax.net.ssl.HttpsURLConnection

/**
 * Tiny HTTP client for the few calls the app makes outside the WebView.
 * It sends the WebView's login cookie, so it works when the server has APP_PASSWORD set.
 * Call it off the main thread.
 */
object Api {

    class HttpError(val code: Int) : Exception("HTTP $code")

    /** Fingerprint of the self-signed certificate to accept; set once from Prefs at start-up. */
    @Volatile
    var pin = ""

    fun get(base: String, path: String): String = request(base + path, "GET", null)

    fun post(base: String, path: String, json: String = "{}"): String = request(base + path, "POST", json)

    private fun request(url: String, method: String, body: String?): String {
        val conn = URL(url).openConnection() as HttpURLConnection
        if (conn is HttpsURLConnection) Tls.apply(conn, pin)
        try {
            conn.requestMethod = method
            conn.connectTimeout = 8_000
            conn.readTimeout = 10_000
            conn.instanceFollowRedirects = false   // a redirect here means "log in first"
            CookieManager.getInstance().getCookie(url)?.let { conn.setRequestProperty("Cookie", it) }
            if (body != null) {
                conn.doOutput = true
                conn.setRequestProperty("Content-Type", "application/json")
                conn.outputStream.use { it.write(body.toByteArray()) }
            }
            val code = conn.responseCode
            if (code !in 200..299) throw HttpError(code)
            return conn.inputStream.bufferedReader().use { it.readText() }
        } finally {
            conn.disconnect()
        }
    }
}
