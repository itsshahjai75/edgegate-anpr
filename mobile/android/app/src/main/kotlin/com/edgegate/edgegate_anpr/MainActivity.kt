package com.edgegate.edgegate_anpr

import android.app.Activity
import android.app.KeyguardManager
import android.content.ContentValues
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import androidx.core.content.FileProvider
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel
import java.io.File

class MainActivity : FlutterActivity() {
    private val authChannelName = "edgegate/device_auth"
    private val shareChannelName = "edgegate/share"
    private val authRequestCode = 9042
    private var pendingAuthResult: MethodChannel.Result? = null

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)

        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, authChannelName).setMethodCallHandler { call, result ->
            val keyguard = getSystemService(Context.KEYGUARD_SERVICE) as? KeyguardManager
            when (call.method) {
                "canAuthenticate" -> {
                    result.success(keyguard?.isDeviceSecure == true)
                }
                "authenticate" -> {
                    if (keyguard == null || !keyguard.isDeviceSecure) {
                        result.success(false)
                        return@setMethodCallHandler
                    }
                    val title = call.argument<String>("title") ?: "EdgeGate Quick Unlock"
                    val subtitle = call.argument<String>("subtitle") ?: "Use fingerprint, face, or device PIN"
                    @Suppress("DEPRECATION")
                    val intent: Intent? = keyguard.createConfirmDeviceCredentialIntent(title, subtitle)
                    if (intent == null) {
                        result.success(false)
                        return@setMethodCallHandler
                    }
                    pendingAuthResult = result
                    @Suppress("DEPRECATION")
                    startActivityForResult(intent, authRequestCode)
                }
                else -> result.notImplemented()
            }
        }

        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, shareChannelName).setMethodCallHandler { call, result ->
            when (call.method) {
                "saveToDownloads" -> {
                    try {
                        val filename = call.argument<String>("filename") ?: "EdgeGate_Report.pdf"
                        val mimeType = call.argument<String>("mimeType") ?: "application/pdf"
                        val bytes = call.argument<ByteArray>("bytes")
                        if (bytes == null) {
                            result.error("INVALID_ARGS", "Report bytes missing", null)
                            return@setMethodCallHandler
                        }
                        val savedLocation = saveReportBytesToDownloads(filename, mimeType, bytes)
                        result.success(savedLocation)
                    } catch (e: Exception) {
                        result.error("SAVE_FAILED", e.message, null)
                    }
                }
                "shareFile" -> {
                    try {
                        val filename = call.argument<String>("filename") ?: "EdgeGate_Report.pdf"
                        val mimeType = call.argument<String>("mimeType") ?: "application/pdf"
                        val text = call.argument<String>("text") ?: ""
                        val whatsappOnly = call.argument<Boolean>("whatsappOnly") ?: false
                        val bytes = call.argument<ByteArray>("bytes")
                        if (bytes == null) {
                            result.error("INVALID_ARGS", "Report bytes missing", null)
                            return@setMethodCallHandler
                        }
                        val reportsDir = File(cacheDir, "reports")
                        reportsDir.mkdirs()
                        val outFile = File(reportsDir, filename)
                        outFile.writeBytes(bytes)
                        val uri = FileProvider.getUriForFile(this, "$packageName.fileprovider", outFile)

                        val sendIntent = Intent(Intent.ACTION_SEND).apply {
                            type = mimeType
                            putExtra(Intent.EXTRA_STREAM, uri)
                            if (text.isNotEmpty()) putExtra(Intent.EXTRA_TEXT, text)
                            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                        }
                        if (whatsappOnly) {
                            val waPkg = findInstalledWhatsAppPackage()
                            if (waPkg != null) sendIntent.setPackage(waPkg)
                        }
                        startActivity(Intent.createChooser(sendIntent, "Share Gate Report"))
                        result.success(true)
                    } catch (e: Exception) {
                        result.error("SHARE_FAILED", e.message, null)
                    }
                }
                "shareText" -> {
                    try {
                        val text = call.argument<String>("text") ?: ""
                        val whatsappOnly = call.argument<Boolean>("whatsappOnly") ?: false
                        val sendIntent = Intent(Intent.ACTION_SEND).apply {
                            type = "text/plain"
                            putExtra(Intent.EXTRA_TEXT, text)
                        }
                        if (whatsappOnly) {
                            val waPkg = findInstalledWhatsAppPackage()
                            if (waPkg != null) sendIntent.setPackage(waPkg)
                        }
                        startActivity(Intent.createChooser(sendIntent, "Share Gate Summary"))
                        result.success(true)
                    } catch (e: Exception) {
                        result.error("SHARE_FAILED", e.message, null)
                    }
                }
                else -> result.notImplemented()
            }
        }
    }

    private fun findInstalledWhatsAppPackage(): String? {
        for (pkg in listOf("com.whatsapp", "com.whatsapp.w4b")) {
            try {
                packageManager.getPackageInfo(pkg, PackageManager.GET_ACTIVITIES)
                return pkg
            } catch (_: Exception) {
            }
        }
        return null
    }

    private fun saveReportBytesToDownloads(filename: String, mimeType: String, bytes: ByteArray): String {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            val values = ContentValues().apply {
                put(MediaStore.Downloads.DISPLAY_NAME, filename)
                put(MediaStore.Downloads.MIME_TYPE, mimeType)
                put(MediaStore.Downloads.RELATIVE_PATH, "${Environment.DIRECTORY_DOWNLOADS}/EdgeGate")
            }
            val uri = contentResolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values)
                ?: throw IllegalStateException("Unable to create file in Downloads")
            contentResolver.openOutputStream(uri)?.use { it.write(bytes) }
                ?: throw IllegalStateException("Unable to write to Downloads")
            return "Downloads/EdgeGate/$filename"
        }
        @Suppress("DEPRECATION")
        val dlDir = File(Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS), "EdgeGate")
        dlDir.mkdirs()
        val dest = File(dlDir, filename)
        dest.writeBytes(bytes)
        return dest.absolutePath
    }

    @Suppress("DEPRECATION")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode == authRequestCode) {
            val res = pendingAuthResult
            pendingAuthResult = null
            res?.success(resultCode == Activity.RESULT_OK)
        }
    }
}
