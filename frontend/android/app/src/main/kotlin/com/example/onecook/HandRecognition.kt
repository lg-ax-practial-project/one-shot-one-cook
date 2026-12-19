package com.example.onecook

import android.content.Context
import android.graphics.BitmapFactory
import android.graphics.ImageFormat
import android.graphics.Rect
import android.graphics.YuvImage
import android.os.SystemClock
import com.google.mediapipe.framework.image.BitmapImageBuilder
import com.google.mediapipe.tasks.components.containers.NormalizedLandmark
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
                                    .setNumHands(2)
                                    .setMinHandDetectionConfidence(0.40f)
                                    .setMinHandPresenceConfidence(0.45f)
                                    .build()
                                recognizer = GestureRecognizer.createFromOptions(context, options)
                            }
                            result.success(null)
                        }
                        "frame" -> result.success(recognize(call))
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
            val result = engine.recognizeForVideo(image, options, SystemClock.uptimeMillis())
            var best: String? = null
            var score = 0f
            for (hand in result.gestures()) {
                val gesture = hand.firstOrNull() ?: continue
                val action = when (gesture.categoryName()) {
                    "Thumb_Up" -> "next"
                    "Thumb_Down" -> "previous"
                    "Open_Palm" -> "playVideo"
                    "Closed_Fist" -> "pauseVideo"
                    else -> continue
                }
                val threshold = when (action) {
                    "playVideo" -> 0.60f
                    "next" -> 0.65f
                    else -> 0.75f
                }
                if (gesture.score() >= threshold && gesture.score() > score) {
                    best = action
                    score = gesture.score()
                }
            }
            if ((best == null || best == "pauseVideo") &&
                result.landmarks().any { isThumbUp(it, rotation) }
            ) {
                return "next"
            }
            return best ?: if (result.landmarks().any(::isOpenPalm)) "playVideo" else null
        } finally {
            image.close()
            bitmap.recycle()
        }
    }

    private fun isThumbUp(points: List<NormalizedLandmark>, rotation: Int): Boolean {
        if (points.size < 21) return false
        fun distance(a: NormalizedLandmark, b: NormalizedLandmark): Double {
            val x = (a.x() - b.x()).toDouble()
            val y = (a.y() - b.y()).toDouble()
            val z = (a.z() - b.z()).toDouble()
            return kotlin.math.sqrt(x * x + y * y + z * z)
        }
        val palm = distance(points[0], points[9])
        val joint = points[2]
        val tip = points[4]
        // MediaPipe projects landmarks back to the camera frame.
        val dx = tip.x() - joint.x()
        val dy = tip.y() - joint.y()
        val (side, rise) = when (rotation) {
            90 -> -dy to -dx
            180 -> -dx to dy
            270 -> dy to dx
            else -> dx to -dy
        }
        val thumb = distance(joint, tip)
        if (palm <= 0 || rise < palm * 0.28 ||
            rise < kotlin.math.abs(side) * 0.4 ||
            thumb < palm * 0.45 ||
            thumb < (distance(joint, points[3]) + distance(points[3], tip)) * 0.82
        ) return false

        // Distances are independent of the user's handedness and camera mirroring.
        return listOf(5, 9, 13, 17).all { base ->
            val root = points[base]
            val middle = points[base + 1]
            val end = points[base + 2]
            val fingerTip = points[base + 3]
            val length = distance(root, middle) + distance(middle, end) + distance(end, fingerTip)
            length > 0 && distance(root, fingerTip) <= length * 0.79
        }
    }

    private fun isOpenPalm(points: List<NormalizedLandmark>): Boolean {
        if (points.size < 21) return false
        fun distance(left: NormalizedLandmark, right: NormalizedLandmark) =
            kotlin.math.hypot((left.x() - right.x()).toDouble(), (left.y() - right.y()).toDouble())
        val wrist = points[0]
        // Distances are unchanged when the hand or camera image is mirrored.
        return listOf(5, 9, 13, 17).all { base ->
            val root = points[base]
            val joint = points[base + 1]
            val end = points[base + 2]
            val tip = points[base + 3]
            val length = distance(root, joint) + distance(joint, end) + distance(end, tip)
            length > 0 && distance(root, tip) >= length * 0.83 &&
                distance(wrist, tip) > distance(wrist, joint) * 1.12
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
