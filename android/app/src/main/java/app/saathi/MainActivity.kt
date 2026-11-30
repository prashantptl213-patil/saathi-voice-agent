package app.saathi

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.content.ActivityNotFoundException
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.net.http.SslError
import android.os.Build
import android.os.Bundle
import android.webkit.CookieManager
import android.webkit.PermissionRequest
import android.webkit.SslErrorHandler
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Toast

/** The Saathi web app in a WebView, plus what a browser tab can't do: mic permission, files, local alarms. */
class MainActivity : Activity() {

    private lateinit var web: WebView
    private lateinit var server: String
    private var micRequest: PermissionRequest? = null
    private var fileCallback: ValueCallback<Array<Uri>>? = null

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        server = Prefs(this).serverUrl
        if (server.isEmpty()) {
            openSetup()
            finish()
            return
        }

        web = WebView(this)
        setContentView(web)
        with(web.settings) {
            javaScriptEnabled = true
            domStorageEnabled = true
            mediaPlaybackRequiresUserGesture = false      // replies start playing without a tap
            userAgentString = "$userAgentString SaathiAndroid/${BuildConfig.VERSION_NAME}"
        }
        CookieManager.getInstance().setAcceptCookie(true)
        web.addJavascriptInterface(AppBridge(this), "SaathiApp")
        web.webViewClient = Client()
        web.webChromeClient = Chrome()

        if (savedInstanceState != null) web.restoreState(savedInstanceState) else loadServer()
        askForNotifications()
    }

    fun loadServer() = web.loadUrl(server)

    fun openSetup() = startActivity(Intent(this, SetupActivity::class.java))

    override fun onResume() {
        super.onResume()
        App.visible = true
        val saved = Prefs(this).serverUrl
        if (::web.isInitialized && saved.isNotEmpty() && saved != server) {   // back from "Change server"
            server = saved
            loadServer()
        }
        ReminderSync.now(this)
    }

    override fun onPause() {
        App.visible = false
        CookieManager.getInstance().flush()
        super.onPause()
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        if (::web.isInitialized) web.saveState(outState)
    }

    @Deprecated("Still the simplest way to handle Back in a plain Activity")
    override fun onBackPressed() {
        if (::web.isInitialized && web.canGoBack()) web.goBack() else super.onBackPressed()
    }

    override fun onDestroy() {
        if (::web.isInitialized) web.destroy()
        super.onDestroy()
    }

    // ---- notifications (Android 13+ asks once)
    private fun askForNotifications() {
        val prefs = Prefs(this)
        if (Build.VERSION.SDK_INT >= 33 && !prefs.askedNotifications &&
            checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) {
            prefs.askedNotifications = true
            requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), REQ_NOTIFY)
        }
    }

    // ---- microphone: the page asks, Android asks the user, then we answer the page
    override fun onRequestPermissionsResult(code: Int, permissions: Array<out String>, results: IntArray) {
        super.onRequestPermissionsResult(code, permissions, results)
        if (code != REQ_MIC) return
        val req = micRequest ?: return
        micRequest = null
        if (results.firstOrNull() == PackageManager.PERMISSION_GRANTED) {
            req.grant(arrayOf(PermissionRequest.RESOURCE_AUDIO_CAPTURE))
        } else {
            req.deny()
        }
    }

    // ---- file picker for "Add documents"
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode == REQ_FILE) {
            fileCallback?.onReceiveValue(WebChromeClient.FileChooserParams.parseResult(resultCode, data))
            fileCallback = null
        }
    }

    private inner class Chrome : WebChromeClient() {

        override fun onPermissionRequest(request: PermissionRequest) = runOnUiThread {
            val wantsMic = PermissionRequest.RESOURCE_AUDIO_CAPTURE in request.resources
            if (!wantsMic || !request.origin.toString().startsWith(server)) {
                request.deny()
            } else if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) {
                request.grant(arrayOf(PermissionRequest.RESOURCE_AUDIO_CAPTURE))
            } else {
                micRequest = request
                requestPermissions(arrayOf(Manifest.permission.RECORD_AUDIO), REQ_MIC)
            }
        }

        override fun onShowFileChooser(
            view: WebView, callback: ValueCallback<Array<Uri>>, params: FileChooserParams,
        ): Boolean {
            fileCallback?.onReceiveValue(null)
            fileCallback = callback
            return try {
                startActivityForResult(params.createIntent(), REQ_FILE)
                true
            } catch (e: ActivityNotFoundException) {
                fileCallback = null
                false
            }
        }
    }

    private inner class Client : WebViewClient() {

        // our pages stay here; anything else (cricket links, web results) opens in the browser
        override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
            val url = request.url.toString()
            if (url.startsWith(server)) return false
            openOutside(url)
            return true
        }

        // only the certificate the user trusted in setup (self-signed, see make_cert.py); anything else stops
        override fun onReceivedSslError(view: WebView, handler: SslErrorHandler, error: SslError) {
            val pin = Prefs(this@MainActivity).certPin
            if (pin.isNotEmpty() && Tls.fingerprint(error.certificate) == pin) {
                handler.proceed()
            } else {
                handler.cancel()
                view.loadDataWithBaseURL(null, offlinePage(getString(R.string.cert_changed)), "text/html", "utf-8", null)
            }
        }

        override fun onReceivedError(view: WebView, request: WebResourceRequest, error: WebResourceError) {
            if (request.isForMainFrame) view.loadDataWithBaseURL(null, offlinePage(error.description), "text/html", "utf-8", null)
        }
    }

    // tel:, sms:, mailto:, upi:, google.navigation:, wa.me and other links go to the app that handles them.
    // intent:// links (Ola, Rapido) name an app package and a website to use if it isn't installed.
    private fun openOutside(url: String) {
        try {
            if (url.startsWith("intent:")) {
                val intent = Intent.parseUri(url, Intent.URI_INTENT_SCHEME).apply {
                    // opening an app's home screen (MAIN) is fine; anything else only if it accepts web links
                    if (action != Intent.ACTION_MAIN) addCategory(Intent.CATEGORY_BROWSABLE)
                    component = null
                    selector = null
                }
                try {
                    startActivity(intent)
                } catch (e: ActivityNotFoundException) {
                    val fallback = intent.getStringExtra("browser_fallback_url")
                    if (fallback != null) startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(fallback))) else throw e
                }
            } else {
                startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)))
            }
        } catch (e: Exception) {
            Toast.makeText(this, getString(R.string.no_app), Toast.LENGTH_SHORT).show()
        }
    }

    private fun offlinePage(why: CharSequence) = """
        <html><head><meta name="viewport" content="width=device-width, initial-scale=1">
        <style>body{font-family:sans-serif;padding:32px;color:#333;background:#f8f7f4}
        button{display:block;width:100%;margin-top:12px;padding:14px;border-radius:12px;border:0;font-size:16px}
        .p{background:#0f766e;color:#fff}</style></head><body>
        <h2>${getString(R.string.offline_title)}</h2>
        <p>${getString(R.string.offline_body, server)}</p>
        <p style="color:#888;font-size:13px">$why</p>
        <button class="p" onclick="SaathiApp.retry()">${getString(R.string.retry)}</button>
        <button onclick="SaathiApp.changeServer()">${getString(R.string.change_server)}</button>
        </body></html>
    """.trimIndent()

    companion object {
        private const val REQ_MIC = 1
        private const val REQ_FILE = 2
        private const val REQ_NOTIFY = 3
    }
}
