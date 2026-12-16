package com.example.onecook

import android.content.Intent
import android.util.AtomicFile
import java.io.File
import java.io.FileNotFoundException
import java.io.IOException
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel

class MainActivity : FlutterActivity() {
    private var pendingShare: String? = null
    private var shareChannel: MethodChannel? = null
    private var handRecognition: HandRecognition? = null
    private val guestToken by lazy { AtomicFile(File(noBackupFilesDir, "guest-session")) }

    private val uiPreferences by lazy { getSharedPreferences("cooking-ui", MODE_PRIVATE) }

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        val messenger = flutterEngine.dartExecutor.binaryMessenger
        handRecognition = HandRecognition(applicationContext, messenger)
        shareChannel = MethodChannel(messenger, "onecook/share").apply {
            setMethodCallHandler { call, result ->
                try {
                    when (call.method) {
                        "takeSharedText" -> {
                            val shared = pendingShare
                            pendingShare = null
                            result.success(shared)
                        }
                        "readGuestToken" -> result.success(readGuestToken())
                        "writeGuestToken" -> {
                            writeGuestToken(call.arguments as? String)
                            result.success(null)
                        }
                        "readVideoSelection" ->
                            result.success(uiPreferences.getString("videoSelection", null))
                        "writeVideoSelection" -> {
                            uiPreferences.edit().putString("videoSelection", call.arguments as String).apply()
                            result.success(null)
                        }
                        "readCookingSettings" ->
                            result.success(uiPreferences.getString("cookingSettings", null))
                        "writeCookingSettings" -> {
                            uiPreferences.edit().putString("cookingSettings", call.arguments as String).apply()
                            result.success(null)
                        }
                        "hasSeenCookingTutorial" ->
                            result.success(uiPreferences.getBoolean("cookingTutorialSeen", false))
                        "dismissCookingTutorial" -> {
                            uiPreferences.edit().putBoolean("cookingTutorialSeen", true).apply()
                            result.success(null)
                        }
                        else -> result.notImplemented()
                    }
                } catch (_: IOException) {
                    result.error("GUEST_STORAGE_FAILED", "체험 정보를 저장하거나 읽을 수 없어요.", null)
                }
            }
        }
        storeShare(intent)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        storeShare(intent)
    }

    override fun cleanUpFlutterEngine(flutterEngine: FlutterEngine) {
        shareChannel?.setMethodCallHandler(null)
        shareChannel = null
        handRecognition?.close()
        handRecognition = null
        super.cleanUpFlutterEngine(flutterEngine)
    }

    private fun readGuestToken(): String? = try {
        guestToken.readFully().toString(Charsets.UTF_8)
    } catch (_: FileNotFoundException) {
        null
    }

    private fun writeGuestToken(token: String?) {
        if (token == null) {
            guestToken.delete()
            return
        }
        val output = guestToken.startWrite()
        try {
            output.write(token.toByteArray(Charsets.UTF_8))
            guestToken.finishWrite(output)
        } catch (error: IOException) {
            guestToken.failWrite(output)
            throw error
        }
    }

    private fun storeShare(intent: Intent?) {
        if (intent?.action != Intent.ACTION_SEND || intent.type != "text/plain") return
        val text = intent.getCharSequenceExtra(Intent.EXTRA_TEXT)?.toString()?.trim()
        intent.removeExtra(Intent.EXTRA_TEXT)
        if (text.isNullOrEmpty() || text.length > 4096) return
        pendingShare = text
        shareChannel?.invokeMethod("shareAvailable", null)
    }
}
