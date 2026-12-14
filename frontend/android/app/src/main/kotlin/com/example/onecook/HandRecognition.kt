package com.example.onecook

import android.content.Context
import android.graphics.BitmapFactory
import android.graphics.ImageFormat
import android.graphics.Rect
import android.graphics.YuvImage
import android.os.SystemClock
import com.google.mediapipe.framework.image.BitmapImageBuilder
import com.google.mediapipe.tasks.core.BaseOptions
import com.google.mediapipe.tasks.vision.core.ImageProcessingOptions
import com.google.mediapipe.tasks.vision.core.RunningMode
import com.google.mediapipe.tasks.vision.gesturerecognizer.GestureRecognizer
import io.flutter.plugin.common.BinaryMessenger
import io.flutter.plugin.common.MethodCall
import io.flutter.plugin.common.MethodChannel
import java.io.ByteArrayOutputStream
import java.util.concurrent.Executors

internal class HandRecognition(context: Context, messenger: BinaryMessenger) {
    private val channel = MethodChannel(messenger, "onecook/gestures")
    private val worker = Executors.newSingleThreadExecutor()
    private var recognizer: GestureRecognizer? = null

    init {
        channel.setMethodCallHandler { call, result ->
            worker.execute {
                try {
                    when (call.method) {
                        "start" -> {
                            if (recognizer == null) {
                                val base = BaseOptions.builder()
                                    .setModelAssetPath("gesture_recognizer.task").build()
                                val options = GestureRecognizer.GestureRecognizerOptions.builder()
                                    .setBaseOptions(base)
                                    .setRunningMode(RunningMode.VIDEO)
                                    .setNumHands(1)
                                    .build()
                                recognizer = GestureRecognizer.createFromOptions(context, options)
                            }
                            result.success(null)
                        }
                        "frame" -> result.success(recognize(call))
                        "stop" -> {
                            recognizer?.close()
                            recognizer = null
                            result.success(null)
                        }
                        else -> result.notImplemented()
                    }
                } catch (error: Exception) {
                    result.error("GESTURE_FAILED", "손동작 인식을 사용할 수 없어요.", null)
                } catch (error: LinkageError) {
                    result.error("GESTURE_UNAVAILABLE", "이 기기에서 손동작 인식을 사용할 수 없어요.", null)
                }
            }
        }
    }

    private fun recognize(call: MethodCall): String? {
        val engine = recognizer ?: return null
        val data = requireNotNull(call.argument<ByteArray>("bytes"))
        val width = requireNotNull(call.argument<Int>("width"))
        val height = requireNotNull(call.argument<Int>("height"))
        val rotation = requireNotNull(call.argument<Int>("rotation"))
        require(width in 2..1920 && height in 2..1920 && data.size == width * height * 3 / 2)
        val encoded = ByteArrayOutputStream()
        val yuv = YuvImage(data, ImageFormat.NV21, width, height, null)
        check(yuv.compressToJpeg(Rect(0, 0, width, height), 80, encoded))
        val jpeg = encoded.toByteArray()
        val bitmap = checkNotNull(BitmapFactory.decodeByteArray(jpeg, 0, jpeg.size))
        val image = BitmapImageBuilder(bitmap).build()
        try {
            val options = ImageProcessingOptions.builder().setRotationDegrees(rotation).build()
            val gesture = engine.recognizeForVideo(image, options, SystemClock.uptimeMillis())
                .gestures().firstOrNull()?.firstOrNull() ?: return null
            if (gesture.score() < 0.75f) return null
            return when (gesture.categoryName()) {
                "Thumb_Up" -> "next"
                "Thumb_Down" -> "previous"
                "Open_Palm" -> "playVideo"
                "Closed_Fist" -> "pauseVideo"
                else -> null
            }
        } finally {
            image.close()
            bitmap.recycle()
        }
    }

    fun close() {
        channel.setMethodCallHandler(null)
        worker.execute {
            recognizer?.close()
            recognizer = null
        }
        worker.shutdown()
    }
}
