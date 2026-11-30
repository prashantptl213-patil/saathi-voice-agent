package app.saathi

import android.net.http.SslCertificate
import android.os.Build
import java.net.URL
import java.security.KeyStore
import java.security.MessageDigest
import java.security.cert.CertificateException
import java.security.cert.X509Certificate
import javax.net.ssl.HttpsURLConnection
import javax.net.ssl.SSLContext
import javax.net.ssl.TrustManagerFactory
import javax.net.ssl.X509TrustManager

/**
 * A Saathi server on your own PC uses a self-signed certificate (scripts/setup/make_cert.py).
 * The user trusts it once by its SHA-256 fingerprint; after that we accept exactly that certificate
 * (plus anything the system trusts normally, e.g. Cloud Run).
 */
object Tls {

    fun fingerprint(der: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(der).joinToString(":") { "%02X".format(it) }

    /** Fingerprint of a WebView certificate (no public getter before Android 10). */
    fun fingerprint(cert: SslCertificate): String? {
        val der = if (Build.VERSION.SDK_INT >= 29) {
            cert.x509Certificate?.encoded
        } else {
            SslCertificate.saveState(cert).getByteArray("x509-certificate")
        }
        return der?.let(::fingerprint)
    }

    /** Use the pinned certificate (if any) for this connection. */
    fun apply(conn: HttpsURLConnection, pin: String) {
        if (pin.isEmpty()) return
        val tm = PinnedTrustManager(pin)
        conn.sslSocketFactory = SSLContext.getInstance("TLS").apply { init(null, arrayOf(tm), null) }.socketFactory
        // the pinned cert is checked above; its name may not match the IP the phone used
        conn.setHostnameVerifier { host, session ->
            val leaf = session.peerCertificates.firstOrNull() as? X509Certificate
            (leaf != null && fingerprint(leaf.encoded) == pin) ||
                HttpsURLConnection.getDefaultHostnameVerifier().verify(host, session)
        }
    }

    /** The server's certificate fingerprint, read without trusting it (only to show it to the user). */
    fun peek(url: String): String? = runCatching {
        var seen: String? = null
        val conn = URL(url).openConnection() as HttpsURLConnection
        val record = object : X509TrustManager {
            override fun checkClientTrusted(chain: Array<X509Certificate>, authType: String) = Unit
            override fun checkServerTrusted(chain: Array<X509Certificate>, authType: String) {
                seen = fingerprint(chain[0].encoded)
                throw CertificateException("peek only")   // never send anything to an untrusted server
            }
            override fun getAcceptedIssuers(): Array<X509Certificate> = emptyArray()
        }
        conn.sslSocketFactory = SSLContext.getInstance("TLS").apply { init(null, arrayOf(record), null) }.socketFactory
        conn.connectTimeout = 8_000
        runCatching { conn.connect() }
        conn.disconnect()
        seen
    }.getOrNull()

    private class PinnedTrustManager(private val pin: String) : X509TrustManager {
        private val system: X509TrustManager = TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm())
            .apply { init(null as KeyStore?) }
            .trustManagers.filterIsInstance<X509TrustManager>().first()

        override fun checkClientTrusted(chain: Array<X509Certificate>, authType: String) =
            system.checkClientTrusted(chain, authType)

        override fun checkServerTrusted(chain: Array<X509Certificate>, authType: String) {
            if (fingerprint(chain[0].encoded) == pin) return
            system.checkServerTrusted(chain, authType)
        }

        override fun getAcceptedIssuers(): Array<X509Certificate> = system.acceptedIssuers
    }
}
