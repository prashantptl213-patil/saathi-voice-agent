# The web page calls these through window.SaathiApp
-keepclassmembers class app.saathi.AppBridge {
    @android.webkit.JavascriptInterface <methods>;
}
