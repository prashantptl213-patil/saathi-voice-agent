package app.saathi

import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.os.Bundle
import android.view.inputmethod.EditorInfo
import android.widget.Button
import android.widget.EditText
import android.widget.TextView
import javax.net.ssl.SSLException

/** First run (or "Change server"): where is your Saathi server? */
class SetupActivity : Activity() {

    private lateinit var url: EditText
    private lateinit var status: TextView
    private lateinit var connect: Button

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_setup)
        url = findViewById(R.id.server_url)
        status = findViewById(R.id.status)
        connect = findViewById(R.id.connect)

        url.setText(Prefs(this).serverUrl)
        connect.setOnClickListener { check() }
        url.setOnEditorActionListener { _, action, _ ->
            if (action == EditorInfo.IME_ACTION_GO) check()
            action == EditorInfo.IME_ACTION_GO
        }
    }

    private fun check() {
        val server = normalize(url.text.toString())
        if (server.isEmpty()) {
            status.setText(R.string.setup_empty)
            return
        }
        connect.isEnabled = false
        status.setText(R.string.setup_checking)
        Thread {
            // Cloud Run keeps every path ending in "z" (/healthz) for itself, so try /health first, and the
            // app manifest (public on every Saathi version) last
            val probes = listOf("/health" to "\"ok\"", "/healthz" to "\"ok\"", "/manifest.webmanifest" to "Saathi")
            var result: Result<String> = Result.failure(Exception("not tried"))
            var ok = false
            for ((path, mark) in probes) {
                result = runCatching { Api.get(server, path) }
                if (result.getOrNull()?.contains(mark) == true) { ok = true; break }
                if (result.exceptionOrNull() is SSLException) break   // a certificate question, not a missing path
            }
            // a self-signed certificate (make_cert.py): read its fingerprint so the user can decide
            val fp = if (!ok && server.startsWith("https://") && result.exceptionOrNull() is SSLException) {
                Tls.peek(server)
            } else null
            runOnUiThread {
                connect.isEnabled = true
                when {
                    ok -> done(server)
                    fp != null -> askToTrust(fp)
                    else -> { status.text = getString(R.string.setup_failed, server) }
                }
            }
        }.start()
    }

    private fun askToTrust(fp: String) {
        status.text = ""
        AlertDialog.Builder(this)
            .setTitle(R.string.trust_title)
            .setMessage(getString(R.string.trust_body, fp))
            .setPositiveButton(R.string.trust) { _, _ ->
                Prefs(this).certPin = fp
                Api.pin = fp
                check()
            }
            .setNegativeButton(android.R.string.cancel, null)
            .show()
    }

    private fun done(server: String) {
        Prefs(this).serverUrl = server
        startActivity(Intent(this, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP))
        finish()
    }

    /** "192.168.1.10:8000" -> "http://192.168.1.10:8000" */
    private fun normalize(raw: String): String {
        val s = raw.trim().trimEnd('/')
        if (s.isEmpty()) return s
        return if (s.startsWith("http://") || s.startsWith("https://")) s else "http://$s"
    }
}
