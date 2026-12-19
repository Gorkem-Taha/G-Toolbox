# Keep WebView JavaScript bridge class and all @JavascriptInterface methods
-keepattributes JavascriptInterface,Annotation
-keepclassmembers class com.gtoolbox.app.MainActivity$AndroidBridge {
    @android.webkit.JavascriptInterface <methods>;
}
-keep class com.gtoolbox.app.MainActivity$AndroidBridge { *; }
